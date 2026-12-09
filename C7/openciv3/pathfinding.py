"""Movement costs and shortest unit routes on the staggered world map."""
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from heapq import heappop, heappush
from itertools import count

from .game_state import GameState
from .hydrology import is_water, land_strip, river_edges
from .naval_risk import SINKING_FLAGS, hazardous_waters, movement_allowance, safe_sea_travel
from .rules import TechnologyEffect, Terrain
from .unit_entry import EntryIndex, EntryIntent, resolve_entry
from .unit_rules import UnitAbility, UnitDomain
from .units import Unit
from .visibility import DIRECTIONS, TileKnowledge, empty_tile_knowledge
from .world import Overlay, Tile

Point = tuple[int, int]
EPSILON = 0.0001
ROAD_FLAG = int(Overlay.ROAD)
COBBLESTONE_FLAG = int(Overlay.COBBLESTONE_ROAD)
RAILROAD_FLAG = int(Overlay.RAILROAD)


def movement_cost(game: GameState, owner: int, source: Tile, target: Tile,
                  *, passage: frozenset[int] = frozenset(), prototype: int | None = None,
                  respect_fog: bool = True) -> float:
    """Cost of one edge; passage lists civilizations granting right of passage.

    Persistent relationship grants are included; explicit grants can supplement them.
    """
    return MovementCosts(game, owner, passage, prototype, respect_fog).edge(source, target)


@dataclass
class MovementCosts:
    """Reuse the fixed rules and territorial context during a route search."""

    game: GameState
    owner: int
    passage: frozenset[int]
    prototype: int | None
    respect_fog: bool
    preview: bool = False
    knowledge: TileKnowledge = field(default_factory=empty_tile_knowledge)
    terrains: tuple[Terrain, ...] = ()
    exempt: frozenset[int] = frozenset()
    all_terrain_as_roads: bool = False
    bridges: bool = False
    city_owners: dict[int, int] = field(default_factory=dict)
    city_points: set[tuple[int, int]] = field(default_factory=set)
    road: float = 0.0
    railroad: float = 0.0

    def __post_init__(self) -> None:
        self.passage = self.passage | self.game.diplomacy.passage_grants(self.owner, self.game.turn)
        player = self.game.players[self.owner]
        self.preview = self.respect_fog and self.game.is_human_controlled(player)
        self.knowledge = self.game.visibility[self.owner]
        rules = self.game.scenario.rules
        self.terrains = rules.terrains
        kind = rules.units[self.prototype] if self.prototype is not None else None
        self.exempt = frozenset(kind.ignore_movement_cost) if kind is not None else frozenset()
        self.all_terrain_as_roads = kind is not None and bool(kind.abilities & UnitAbility.ALL_TERRAIN_AS_ROADS)
        self.bridges = any(rules.technologies[tech].effects & TechnologyEffect.BRIDGES
                           for tech in player.known_technologies)
        self.city_owners = {city.id: city.owner for city in self.game.cities}
        self.city_points = {(city.x, city.y) for city in self.game.cities}
        self.road = rules.global_rules[0].road_movement_cost if rules.global_rules else 1 / 3
        self.railroad = rules.global_rules[0].railroad_movement_cost if rules.global_rules else 0.0

    def _improvement(self, tile: Tile) -> float | None:
        point = (tile.x, tile.y)
        flags = (self.knowledge.known_overlays.get(point, Overlay(0))
                 if self.preview and point not in self.knowledge.visible else tile.overlays)
        overlay_bits = int(flags)
        if overlay_bits & RAILROAD_FLAG:
            return None if self.railroad == -1 else self.railroad
        if overlay_bits & COBBLESTONE_FLAG:
            return None if self.road == -1 else self.road / 2
        if overlay_bits & ROAD_FLAG:
            return None if self.road == -1 else self.road
        return 0.0 if point in self.city_points else None

    def _has_road_access(self, source: Tile, target: Tile) -> bool:
        owners = [self.city_owners[claim] if (claim := self.game.ownership.get((tile.x, tile.y))) is not None else None
                  for tile in (source, target)]
        return (all(value in (None, self.owner) for value in owners)
                or any(value != self.owner and value in self.passage for value in owners))

    def has_rail_connection(self, source: Tile, target: Tile) -> bool:
        """C# skips the run clip based on rail overlays and passage rights."""
        return bool(source.overlays & target.overlays & Overlay.RAILROAD) and self._has_road_access(source, target)

    def edge(self, source: Tile, target: Tile) -> float:
        point = (target.x, target.y)
        known = point in self.knowledge.known
        if self.preview and not known:
            return min(1.0, self.road) if self.all_terrain_as_roads and self.road >= 0 else 1.0
        terrain = (self.knowledge.known_terrain.get(point, target.overlay_terrain)
                   if self.preview and point not in self.knowledge.visible else target.overlay_terrain)
        terrain_cost = float(self.terrains[terrain].movement_cost)
        if terrain in self.exempt:
            terrain_cost = min(terrain_cost, 1.0)
        if self.all_terrain_as_roads and self.road >= 0:
            terrain_cost = min(terrain_cost, self.road)
        if not self.bridges:
            world = self.game.world
            river = river_edges(world, source)
            if any(river & (1 << index) and world.tile_at(source.x + dx, source.y + dy) == target
                   for index, (dx, dy) in enumerate(DIRECTIONS)):
                return terrain_cost
        if (known or not self.respect_fog) and not self._has_road_access(source, target):
            return terrain_cost
        if is_water(source) and point in self.city_points:
            return min(1.0, terrain_cost) if self.all_terrain_as_roads else 1.0
        first, second = self._improvement(source), self._improvement(target)
        if first is None or second is None:
            return terrain_cost
        improvement_cost = max(first, second)
        return min(terrain_cost, improvement_cost) if self.all_terrain_as_roads else improvement_cost


@dataclass(frozen=True)
class UnitPath:
    destination: Point
    steps: tuple[Point, ...]
    reachable: bool
    cost: float = 0.0

    def turns(self, game: GameState, unit: Unit, *, passage: frozenset[int] = frozenset()) -> int:
        """Legacy goto estimate; -1 means no steps, zero means all-rail travel."""
        return self.estimate(game, unit, passage=passage)[0]

    def estimate(self, game: GameState, unit: Unit, *,
                 passage: frozenset[int] = frozenset()) -> tuple[int, tuple[Point, ...]]:
        """Return the turn estimate and the scheduled stops, including the destination."""
        if not self.reachable or not self.steps:
            return -1, ()
        maximum = movement_allowance(game, unit)
        remaining = unit.movement_remaining
        turns = 0
        stops: list[Point] = []
        source = game.world.tile_at(unit.x, unit.y)
        if source is None:
            raise ValueError("Unit is outside the map")
        costs = MovementCosts(game, unit.owner, passage, unit.prototype, True)
        for point in self.steps:
            target = game.world.tile_at(*point)
            if target is None:
                raise ValueError("Path is outside the map")
            cost = costs.edge(source, target)
            remaining = max(0.0, remaining - cost)
            if remaining <= EPSILON:
                turns += 1
                stops.append(point)
                remaining = float(maximum)
            source = target
        if remaining < (unit.movement_remaining if turns == 0 else maximum) - EPSILON:
            turns += 1
        if not stops or stops[-1] != self.destination:
            stops.append(self.destination)
        return turns, tuple(stops)


def find_path(game: GameState, unit: Unit, destination: Tile,
              *, passage: frozenset[int] = frozenset(), blocked: frozenset[Point] = frozenset()) -> UnitPath:
    """Shortest normalized-turn route to a single destination."""
    return next(find_paths(game, unit, (destination,), passage=passage, blocked=blocked))


def find_goto_path(game: GameState, unit: Unit, destination: Tile) -> UnitPath:
    """Treat a legal adjacent destination as a single step in the player UI."""
    world = game.world
    origin = world.tile_at(unit.x, unit.y)
    kind = game.scenario.rules.units[unit.prototype]
    maximum = movement_allowance(game, unit)
    if (origin is not None and maximum > 0 and destination in world.neighbors(origin)
            and resolve_entry(game, unit, destination).forceable
            and not (kind.domain == UnitDomain.SEA and land_strip(world, origin, destination))):
        point = destination.x, destination.y
        cost = movement_cost(game, unit.owner, origin, destination, prototype=unit.prototype)
        return UnitPath(point, (point,), True, min(1.0, cost / maximum))
    return find_path(game, unit, destination)


def describe_route(
    game: GameState, unit: Unit, destination: Tile,
) -> tuple[Point, list[Point], int, list[Point], bool]:
    """Describe the preview using only information visible or known to the player."""
    point = destination.x, destination.y
    path = find_goto_path(game, unit, destination)
    turns, stops = path.estimate(game, unit)
    steps = [(unit.x, unit.y), *path.steps] if path.reachable and path.steps else []
    knowledge = game.visibility[unit.owner]
    encounter = point in knowledge.visible and resolve_entry(game, unit, destination) in (
        EntryIntent.FIGHT, EntryIntent.WAR_DECLARATION, EntryIntent.NOTICE_CITY,
        EntryIntent.NOTICE_UNIT, EntryIntent.NOTICE_ALLIANCE,
    )
    kind = game.scenario.rules.units[unit.prototype]
    hazards: list[Point] = []
    if stops and kind.abilities & SINKING_FLAGS:
        safe_sea = safe_sea_travel(game, unit.owner)
        for stop in stops:
            target = game.world.tile_at(stop[0], stop[1])
            if stop in knowledge.known and target is not None and hazardous_waters(kind, target, safe_sea=safe_sea):
                hazards.append(stop)
    return point, steps, turns, hazards, encounter


def find_paths(game: GameState, unit: Unit, destinations: Sequence[Tile],
               *, passage: frozenset[int] = frozenset(), blocked: frozenset[Point] = frozenset()) -> Iterator[UnitPath]:
    """Yield the shortest route to each destination in the given order.

    Share a Dijkstra search between destinations with the same movement rules.
    A human ship can preview a route to unexplored water without land-strip
    checks, so those destinations use a separate search.
    """
    kind = game.scenario.rules.units[unit.prototype]
    human = game.is_human_controlled(game.players[unit.owner])
    known = game.visibility[unit.owner].known
    by_strip_check: dict[bool, list[Tile]] = {}
    strip_checks: list[bool] = []
    for tile in destinations:
        check = kind.domain == UnitDomain.SEA and (not human or (tile.x, tile.y) in known)
        by_strip_check.setdefault(check, []).append(tile)
        strip_checks.append(check)
    if len(by_strip_check) == 1:
        for check, group in by_strip_check.items():
            for path in _search_paths(game, unit, group, passage, blocked, check_land_strips=check):
                yield path
    elif by_strip_check:
        paths_by_check = {check: list(_search_paths(game, unit, group, passage, blocked, check_land_strips=check))
                          for check, group in by_strip_check.items()}
        offsets = {False: 0, True: 0}
        for check in strip_checks:
            offset = offsets[check]
            yield paths_by_check[check][offset]
            offsets[check] = offset + 1


def _search_paths(game: GameState, unit: Unit, destinations: Sequence[Tile], passage: frozenset[int],
                  blocked: frozenset[Point], *, check_land_strips: bool) -> Iterator[UnitPath]:
    world = game.world
    start = world.tile_at(unit.x, unit.y)
    if start is None:
        raise ValueError("Unit is outside the map")
    origin = (start.x, start.y)
    kind = game.scenario.rules.units[unit.prototype]
    human = game.is_human_controlled(game.players[unit.owner])
    maximum = movement_allowance(game, unit)
    can_move = maximum > 0 and kind.domain != UnitDomain.AIR
    goals: set[Point] = set()
    for tile in destinations:
        point = (tile.x, tile.y)
        if world.tile_at(*point) != tile:
            raise ValueError("Destination is not in this world")
        if can_move and (human or kind.domain == UnitDomain.SEA or is_water(start) or is_water(tile)
                         or start.continent == tile.continent):
            goals.add(point)
    known = game.visibility[unit.owner].known
    own_cities = {(city.x, city.y) for city in game.cities if city.owner == unit.owner}
    movement = MovementCosts(game, unit.owner, passage, unit.prototype, True)
    entry_index = EntryIndex.from_game(game)
    serial = count()
    pending = [(0.0, next(serial), origin)]
    costs = {origin: 0.0}
    previous: dict[Point, Point] = {}
    settled: set[Point] = set()
    terminal: set[Point] = set()
    intents: dict[Point, EntryIntent] = {}
    for destination in destinations:
        goal = (destination.x, destination.y)
        if goal == origin:
            yield UnitPath(goal, (), True)
            continue
        if goal not in goals:
            yield UnitPath(goal, (), False)
            continue
        while pending and goal not in settled:
            cost, _, point = heappop(pending)
            if cost != costs[point]:
                continue
            settled.add(point)
            if point in terminal or (point == goal and len(destinations) == 1):
                continue
            current = world.tile_at(*point)
            assert current is not None
            for neighbor in world.neighbors(current):
                other = (neighbor.x, neighbor.y)
                if other in blocked:
                    continue
                preview_unknown = human and other not in known
                water = is_water(neighbor)
                land_to_water = kind.domain == UnitDomain.LAND and water and not preview_unknown
                if land_to_water and other not in goals:
                    continue
                if kind.domain == UnitDomain.SEA and not water and other not in own_cities and not preview_unknown:
                    continue
                if check_land_strips and land_strip(world, current, neighbor):
                    continue
                intent = intents.get(other)
                if intent is None:
                    intent = resolve_entry(game, unit, neighbor, index=entry_index)
                    intents[other] = intent
                if land_to_water or not intent.peaceful or intent == EntryIntent.LOAD:
                    if other not in goals or not intent.forceable:
                        continue
                    # Boarding and hostile entry can end a route but cannot be traversed.
                    terminal.add(other)
                edge = movement.edge(current, neighbor)
                if edge < 0:
                    raise ValueError("Negative movement cost")
                candidate = cost + min(1.0, edge / maximum)
                if candidate < costs.get(other, 1e300):
                    costs[other] = candidate
                    previous[other] = point
                    heappush(pending, (candidate, next(serial), other))
        if goal not in settled:
            yield UnitPath(goal, (), False)
            continue
        steps = []
        point = goal
        while point != origin:
            steps.append(point)
            point = previous[point]
        yield UnitPath(goal, tuple(reversed(steps)), True, costs[goal])
