"""Movement costs and shortest unit routes on the staggered world map."""
from dataclasses import dataclass, field
from heapq import heappop, heappush
from itertools import count

from .game_state import GameState
from .hydrology import is_water, land_strip, river_edges
from .rules import TechnologyEffect, Terrain
from .unit_entry import EntryIntent, resolve_entry
from .unit_rules import UnitAbility, UnitDomain
from .units import Unit
from .visibility import DIRECTIONS, TileKnowledge, empty_tile_knowledge
from .world import Overlay, Tile

Point = tuple[int, int]
EPSILON = 0.0001


def movement_cost(game: GameState, owner: int, source: Tile, target: Tile,
                  *, passage: frozenset[int] = frozenset(), prototype: int | None = None,
                  respect_fog: bool = True) -> float:
    """Cost of one edge; passage lists civilizations granting right of passage.

    Persistent relationship grants are included; explicit grants can supplement them.
    """
    return _MovementCosts(game, owner, passage, prototype, respect_fog).edge(source, target)


@dataclass
class _MovementCosts:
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
        self.passage = self.passage | self.game.diplomacy.passage_grants(self.owner)
        player = self.game.players[self.owner]
        self.preview = self.respect_fog and player.human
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
        if flags & Overlay.RAILROAD:
            return None if self.railroad == -1 else self.railroad
        if flags & Overlay.ROAD:
            return None if self.road == -1 else self.road
        return 0.0 if point in self.city_points else None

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
        owners = [self.city_owners[claim] if (claim := self.game.ownership.get((tile.x, tile.y))) is not None else None
                  for tile in (source, target)]
        if (known or not self.respect_fog) and not (all(value in (None, self.owner) for value in owners)
                          or any(value != self.owner and value in self.passage for value in owners)):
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
        maximum = game.scenario.rules.units[unit.prototype].movement
        remaining = unit.movement_remaining
        turns = 0
        stops: list[Point] = []
        source = game.world.tile_at(unit.x, unit.y)
        if source is None:
            raise ValueError("Unit is outside the map")
        costs = _MovementCosts(game, unit.owner, passage, unit.prototype, True)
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
              *, passage: frozenset[int] = frozenset()) -> UnitPath:
    """Shortest normalized-turn route using Dijkstra (A* with zero heuristic).

    Zero-cost rail edges require a zero lower bound for an optimal route. Entry
    intent is assessed from the unit's actual position, matching legacy goto.
    """
    world = game.world
    start = world.tile_at(unit.x, unit.y)
    if start is None:
        raise ValueError("Unit is outside the map")
    origin, goal = (start.x, start.y), (destination.x, destination.y)
    missing = UnitPath(goal, (), False)
    if world.tile_at(*goal) != destination:
        raise ValueError("Destination is not in this world")
    if origin == goal:
        return UnitPath(goal, (), True)
    kind = game.scenario.rules.units[unit.prototype]
    human = game.players[unit.owner].human
    if kind.movement <= 0 or kind.domain == UnitDomain.AIR:
        return missing
    if not human and not is_water(start) and not is_water(destination) and start.continent != destination.continent:
        return missing
    known = game.visibility[unit.owner].known
    own_cities = {(city.x, city.y) for city in game.cities if city.owner == unit.owner}
    movement = _MovementCosts(game, unit.owner, passage, unit.prototype, True)
    serial = count()
    pending = [(0.0, next(serial), origin)]
    costs = {origin: 0.0}
    previous: dict[Point, Point] = {}
    while pending:
        cost, _, point = heappop(pending)
        if cost != costs[point]:
            continue
        if point == goal:
            steps = []
            while point != origin:
                steps.append(point)
                point = previous[point]
            return UnitPath(goal, tuple(reversed(steps)), True, cost)
        current = world.tile_at(*point)
        assert current is not None
        for neighbor in world.neighbors(current):
            other = (neighbor.x, neighbor.y)
            if not (human and other not in known):
                if kind.domain == UnitDomain.LAND and is_water(neighbor) and other != goal:
                    continue
                if kind.domain == UnitDomain.SEA and not is_water(neighbor) and other not in own_cities:
                    continue
            if kind.domain == UnitDomain.SEA and (not human or goal in known) and land_strip(world, current, neighbor):
                continue
            intent = resolve_entry(game, unit, neighbor)
            if not (intent.forceable if other == goal else intent.peaceful and intent != EntryIntent.LOAD):
                continue
            edge = movement.edge(current, neighbor)
            if edge < 0:
                raise ValueError("Negative movement cost")
            candidate = cost + min(1.0, edge / kind.movement)
            if candidate < costs.get(other, 1e300):
                costs[other] = candidate
                previous[other] = point
                heappush(pending, (candidate, next(serial), other))
    return missing
