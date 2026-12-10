"""Projects that a player delegates to a worker with the Automate order."""

from dataclasses import dataclass, replace
from heapq import heappop, heappush

from strategy.grid_geometry import distance

from .cities import City
from .citizen_orders import workable_tiles
from .city_economy import city_food
from .game_state import GameState
from .hydrology import Hydrology, is_water, river_edges
from .pathfinding import UnitPath, find_path, find_paths
from .trade_network import TradeNetwork
from .unit_entry import EntryIndex, EntryIntent, resolve_entry
from .unit_rules import UnitDomain, UnitOrder, UnitPrototype
from .units import Unit
from .worker_rules import ORDERS, can_work, improvement_for, is_worker_prototype, order_key, worker_job_cost
from .world import LAND_ROUTES, Overlay, Tile, WorldMap
from .yields import tile_yield

Point = tuple[int, int]
_WORK_PRIORITIES = (Overlay.ROAD, Overlay.IRRIGATION, Overlay.MINE, Overlay.COBBLESTONE_ROAD, Overlay.RAILROAD)
_AUTOMATION_ORDERS = UnitOrder.AUTOMATE | UnitOrder.BUILD_ROAD | UnitOrder.IRRIGATE | UnitOrder.BUILD_MINE | UnitOrder.BUILD_RAILROAD


@dataclass(frozen=True)
class WorkerProject:
    point: Point
    job: int
    followup: int | None = None


@dataclass(frozen=True)
class AutomatedWorkPlan:
    path: UnitPath
    job: int
    followup: int | None = None


def can_automate_worker(kind: UnitPrototype) -> bool:
    return kind.domain == UnitDomain.LAND and (is_worker_prototype(kind) or bool(kind.orders & _AUTOMATION_ORDERS))


def _point(tile: Tile) -> Point:
    return tile.x, tile.y


def _workable_in_any_city(game: GameState, unit: Unit, tile: Tile) -> bool:
    return any(city.owner == unit.owner and city.size and tile in workable_tiles(game, city) for city in game.cities)


def _can_finish_after_road(game: GameState, unit: Unit, job: int, tile: Tile, *,
                           network: TradeNetwork | None = None, hydro: Hydrology | None = None) -> bool:
    """Check whether the new road would deliver materials for the second job."""
    if can_work(game, unit, job, tile, network=network, hydro=hydro):
        return True
    if not game.scenario.rules.worker_jobs[job].required_resources:
        return False
    routes = network if network is not None else TradeNetwork(game, owner=unit.owner)
    neighbors = {_point(neighbor) for neighbor in game.world.neighbors(tile) if not is_water(neighbor)}
    if not any(not segment.tiles.isdisjoint(neighbors) for segment in routes.segments.get(unit.owner, {}).values()):
        return False
    road = replace(tile, overlays=tile.overlays | Overlay.ROAD)
    point = _point(tile)
    world = replace(game.world, tiles=tuple(road if _point(other) == point else other for other in game.world.tiles))
    preview = replace(game, world=world)
    return can_work(preview, unit, job, road, hydro=hydro)


def keep_automated_job(game: GameState, unit: Unit, plan: AutomatedWorkPlan) -> bool:
    """Revalidate an in-progress project when territory or its plot changes."""
    point = unit.x, unit.y
    tile = game.world.tile_at(*point)
    if tile is None or is_water(tile) or not can_work(game, unit, plan.job, tile):
        return False
    claim = game.ownership.get(point)
    colony = game.scenario.colony_owners(game.world).get(point)
    if (colony not in (None, unit.owner)
            or any(city.id == claim and city.owner != unit.owner for city in game.cities)):
        return False
    if plan.followup is not None:
        return (not tile.overlays & (Overlay.IRRIGATION | Overlay.MINE)
                and _workable_in_any_city(game, unit, tile) and _can_finish_after_road(game, unit, plan.followup, tile))
    improvement = improvement_for(game.scenario.rules.worker_jobs[plan.job])
    if improvement in (Overlay.IRRIGATION, Overlay.MINE):
        return bool(tile.overlays & LAND_ROUTES and not tile.overlays & (Overlay.IRRIGATION | Overlay.MINE)
                    and _workable_in_any_city(game, unit, tile))
    return True


def _corridor(world: WorldMap, start: Point, backbone: set[Point], work: dict[Point, int]) -> list[Point]:
    """Find the least construction work to join a city to the previous ones."""
    pending = [(0, 0, start)]
    costs = {start: (0, 0)}
    previous: dict[Point, Point] = {}
    while pending:
        expense, length, point = heappop(pending)
        if (expense, length) != costs[point]:
            continue
        if point in backbone:
            path = [point]
            while point != start:
                point = previous[point]
                path.append(point)
            return path
        tile = world.tile_at(*point)
        assert tile is not None
        for neighbor in world.neighbors(tile):
            destination = _point(neighbor)
            if destination not in work:
                continue
            cost = expense + (0 if destination in backbone else work[destination]), length + 1
            if destination not in costs or cost < costs[destination]:
                costs[destination] = cost
                previous[destination] = point
                heappush(pending, (cost[0], cost[1], destination))
    return []


@dataclass(frozen=True)
class WorkerSchedule:
    """Find legal city connections and workable improvements for this worker."""

    game: GameState
    unit: Unit
    capital: City | None
    cities: list[City]
    blocked: frozenset[Point]
    territory: dict[Point, int]
    centers: set[Point]
    jobs: dict[Overlay, list[int]]
    network: TradeNetwork | None
    hydro: Hydrology | None

    @classmethod
    def from_game(cls, game: GameState, unit: Unit) -> "WorkerSchedule":
        world = game.world
        cities = [city for city in game.cities if city.owner == unit.owner and city.size]
        first = cities[0] if cities else None
        capital = next((city for city in cities if city.capital), first)
        if capital is not None:
            cities = sorted(cities, key=lambda city: (city.id != capital.id, distance(world, capital, city), city.id))
        index = EntryIndex.from_game(game)
        owners = {city.id: city.owner for city in game.cities}
        territory = game.scenario.colony_owners(world)
        territory.update({point: owners[claim] for point, claim in game.ownership.items()})
        territory.update({point: city.owner for point, city in index.cities.items()})
        passage = game.diplomacy.passage_grants(unit.owner, game.turn)
        blocked: set[Point] = set()
        for tile in world.tiles:
            point = _point(tile)
            owner = territory.get(point)
            if (is_water(tile) or tile.overlays & Overlay.BARBARIAN_CAMP
                    or (owner not in (None, unit.owner) and owner not in passage)
                    or resolve_entry(game, unit, tile, respect_fog=False, index=index) is not EntryIntent.MOVE_FREELY):
                blocked.add(point)
        centers = {(city.x, city.y) for city in cities}
        rules = game.scenario.rules
        known = game.players[unit.owner].known_technologies
        kind = rules.units[unit.prototype]
        jobs: dict[Overlay, list[int]] = {}
        needs_resources = False
        for job_index, job in enumerate(rules.worker_jobs):
            improvement = improvement_for(job)
            allowed = (job_index in kind.worker_jobs if kind.worker_jobs is not None
                       else bool(kind.orders & ORDERS.get(order_key(job), UnitOrder(0))))
            if (allowed and improvement in _WORK_PRIORITIES
                    and (job.prerequisite < 0 or job.prerequisite in known)):
                jobs.setdefault(improvement, []).append(job_index)
                needs_resources |= bool(job.required_resources)
        network = TradeNetwork(game, owner=unit.owner) if needs_resources else None
        hydro = Hydrology.from_world(world) if Overlay.IRRIGATION in jobs else None
        return cls(game, unit, capital, cities, frozenset(blocked), territory, centers, jobs, network, hydro)

    def job_at(self, tile: Tile, improvement: Overlay, *, after_road: bool = False) -> int | None:
        game, unit = self.game, self.unit
        return min((job for job in self.jobs.get(improvement, [])
                    if (_can_finish_after_road(game, unit, job, tile, network=self.network, hydro=self.hydro)
                        if after_road else can_work(game, unit, job, tile, network=self.network, hydro=self.hydro))),
                   key=lambda job: game.scenario.rules.worker_jobs[job].turns_to_complete, default=None)

    def connections(self, surface: Overlay) -> list[list[WorkerProject]]:
        if len(self.cities) < 2 or surface not in self.jobs:
            return []
        work: dict[Point, int] = {}
        jobs: dict[Point, int] = {}
        ready = LAND_ROUTES if surface == Overlay.ROAD else surface | Overlay.RAILROAD
        for tile in self.game.world.tiles:
            point = _point(tile)
            if point in self.blocked:
                continue
            if point in self.centers or tile.overlays & ready:
                work[point] = 0
            elif (self.territory.get(point) in (None, self.unit.owner)
                  and (surface == Overlay.ROAD or tile.overlays & LAND_ROUTES)):
                job = self.job_at(tile, surface)
                if job is not None:
                    work[point] = worker_job_cost(self.game, tile, self.game.scenario.rules.worker_jobs[job])
                    jobs[point] = job

        backbone: set[Point] = set()
        projects: list[list[WorkerProject]] = []
        for city in self.cities:
            point = city.x, city.y
            if point not in work or point in backbone:
                continue
            path = _corridor(self.game.world, point, backbone, work) if backbone else []
            required = [WorkerProject(target, jobs[target]) for target in path
                        if target not in backbone and target in jobs]
            if required:
                projects.append(required)
            backbone.update(path)
            backbone.add(point)
        return projects

    def development(self, improvement: Overlay) -> list[WorkerProject]:
        if improvement not in self.jobs:
            return []
        game, unit = self.game, self.unit
        origin = game.world.tile_at(unit.x, unit.y)
        assert origin is not None
        player = game.players[unit.owner]
        civilization = game.scenario.civilizations[unit.owner]
        rules = game.scenario.rules
        ranked: dict[Point, tuple[tuple[int, int, int, int, int], WorkerProject]] = {}
        for city in self.cities:
            if improvement == Overlay.MINE and game.uses_village_economy(city):
                continue
            worked = {resident.tile_worked for resident in city.residents}
            surplus = city_food(game, city, self.hydro).surplus if improvement == Overlay.IRRIGATION else 0
            for tile in workable_tiles(game, city):
                point = _point(tile)
                if point in self.blocked or tile.overlays & (Overlay.IRRIGATION | Overlay.MINE):
                    continue
                developed_road = bool(tile.overlays & LAND_ROUTES)
                base = tile if developed_road else replace(tile, overlays=tile.overlays | Overlay.ROAD)
                improved = replace(base, overlays=base.overlays | improvement)
                river = bool(river_edges(game.world, tile))
                before = tile_yield(base, player, civilization, rules, river=river)
                after = tile_yield(improved, player, civilization, rules, river=river)
                gain = after.food - before.food if improvement == Overlay.IRRIGATION else after.shields - before.shields
                if gain <= 0:
                    continue
                job = self.job_at(tile, improvement, after_road=not developed_road)
                if job is None:
                    continue
                first = job if developed_road else self.job_at(tile, Overlay.ROAD)
                if first is None:
                    continue
                rank = (-gain, -int(point in worked), surplus, distance(game.world, origin, tile), city.id)
                best = ranked.get(point)
                if best is None or rank < best[0]:
                    ranked[point] = rank, WorkerProject(point, first, None if developed_road else job)
        return [project for _, project in sorted(ranked.values(), key=lambda entry: (entry[0], entry[1].point))]

    def choose(self, groups: list[list[WorkerProject]], reserved: set[Point]) -> tuple[AutomatedWorkPlan | None, bool]:
        game, unit = self.game, self.unit
        tiles: list[Tile] = []
        projects: list[tuple[int, WorkerProject]] = []
        for index, group in enumerate(groups):
            for project in group:
                tile = game.world.tile_at(*project.point)
                assert tile is not None
                tiles.append(tile)
                projects.append((index, project))
        paths = find_paths(game, unit, tiles, blocked=self.blocked)
        current_group = -1
        waiting = False
        for (index, project), path in zip(projects, paths):
            if waiting and index != current_group:
                return None, True
            current_group = index
            if path.reachable:
                if project.point not in reserved:
                    return AutomatedWorkPlan(path, project.job, project.followup), False
                waiting = True
        return None, waiting

    def finish_pair(self, previous: AutomatedWorkPlan | None) -> AutomatedWorkPlan | None:
        if previous is None or previous.followup is None:
            return None
        job = previous.followup
        point = self.unit.x, self.unit.y
        if point != previous.path.destination or point in self.blocked:
            return None
        tile = self.game.world.tile_at(*point)
        if (tile is not None and tile.overlays & LAND_ROUTES
                and not tile.overlays & (Overlay.IRRIGATION | Overlay.MINE)
                and _workable_in_any_city(self.game, self.unit, tile)
                and can_work(self.game, self.unit, job, tile, network=self.network, hydro=self.hydro)):
            return AutomatedWorkPlan(UnitPath(point, (), True), job)
        return None


def plan_automated_work(game: GameState, unit: Unit, reserved: set[Point],
                        previous: AutomatedWorkPlan | None) -> tuple[AutomatedWorkPlan | None, UnitPath | None]:
    """Return a work project, a route home, or neither while waiting for one."""
    schedule = WorkerSchedule.from_game(game, unit)
    followup = schedule.finish_pair(previous)
    if followup is not None:
        return followup, None
    for surface in _WORK_PRIORITIES:
        groups = ([schedule.development(surface)] if surface in (Overlay.IRRIGATION, Overlay.MINE)
                  else schedule.connections(surface))
        plan, waiting = schedule.choose(groups, reserved)
        if plan is not None or waiting:
            return plan, None
    if schedule.capital is not None:
        home = game.world.tile_at(schedule.capital.x, schedule.capital.y)
        if home is not None and _point(home) not in schedule.blocked:
            return None, find_path(game, unit, home, blocked=schedule.blocked)
    return None, None
