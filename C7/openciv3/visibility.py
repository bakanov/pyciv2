"""Exploration and current visibility on the Conquests staggered grid."""
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace

from .cities import City
from .world_grid import ring
from .rules import RuleCatalog, Terrain
from .unit_rules import UnitAbility
from .units import Unit
from .world import Overlay, Tile, UnitSightKey, WorldMap

Point = tuple[int, int]
DIRECTIONS: tuple[Point, ...] = ((0, -2), (1, -1), (2, 0), (1, 1), (0, 2), (-1, 1), (-2, 0), (-1, -1))
# Conquests terrain indices, independent of translated/modded display names.
HEIGHTS = (0, 0, 0, 0, 0, 2, 4, 1, 1, -2, 4, -2, -2, -2)


def _height(tile: Tile, terrains: Sequence[Terrain]) -> int:
    index = tile.overlay_terrain
    if 0 <= index < len(terrains):
        height = terrains[index].sight_height
        if height is not None:
            return height
    return HEIGHTS[index] if 0 <= index < len(HEIGHTS) else 0


@dataclass
class TileKnowledge:
    known: set[Point] = field(default_factory=set)
    visible: set[Point] = field(default_factory=set)
    frontier: set[Point] = field(default_factory=set)
    known_overlays: dict[Point, Overlay] = field(default_factory=dict)
    known_ruins: set[Point] = field(default_factory=set)
    exploration_targets: dict[int, Point] = field(default_factory=dict)
    fully_explored_oceans: bool = False
    known_terrain: dict[Point, int] = field(default_factory=dict)

    def observe(self, world: WorldMap, visible: set[Point]) -> None:
        """Replace active sight while retaining explored terrain and last-seen overlays."""
        self.visible = set(visible)
        self.reveal(world, visible)

    def reveal(self, world: WorldMap, points: set[Point]) -> "TileKnowledge":
        """Remember supplied terrain without granting active sight."""
        newly_known = points - self.known
        # Older or manually constructed knowledge can omit overlay history.
        rebuild = self.known != self.known_overlays.keys()
        for point in points:
            tile = world.tile_at(*point)
            if tile is None:
                raise ValueError(f"Cannot observe invalid tile {point}")
            self.known.add(point)
            self.known_terrain[point] = tile.overlay_terrain
            self.known_overlays[point] = tile.overlays
            if tile.ruin > 0:
                self.known_ruins.add(point)
            else:
                self.known_ruins.discard(point)
        if rebuild:
            self.frontier.clear()
            newly_known = self.known
        else:
            self.frontier.difference_update(newly_known)
        frontier_points = {(neighbor.x, neighbor.y) for point in newly_known
                           if (tile := world.tile_at(*point)) is not None
                           for neighbor in world.neighbors(tile)
                           if (neighbor.x, neighbor.y) not in self.known}
        self.frontier.update(frontier_points)
        return self


def revealed_knowledge(world: WorldMap) -> TileKnowledge:
    """Create a read-only map view of the current world for Observer Mode."""
    points = {(tile.x, tile.y) for tile in world.tiles}
    return TileKnowledge(
        known=points,
        visible=points,
        known_overlays={(tile.x, tile.y): tile.overlays for tile in world.tiles},
        known_ruins={(tile.x, tile.y) for tile in world.tiles if tile.ruin > 0},
        known_terrain={(tile.x, tile.y): tile.overlay_terrain for tile in world.tiles},
    )


def unit_sight(world: WorldMap, center: Tile, *, radar: bool = False, radar_radius: int = 2,
               terrains: Sequence[Terrain] = ()) -> set[Point]:
    if radar_radius < 0:
        raise ValueError("Radar radius must be nonnegative")
    visible = {(center.x, center.y)}
    if radar:
        for radius in range(radar_radius + 1):
            visible.update((tile.x, tile.y) for tile in ring(world, center, radius))
        return visible
    unit_height = _height(center, terrains)
    for inner_direction, (dx, dy) in enumerate(DIRECTIONS):
        inner = world.tile_at(center.x + dx, center.y + dy)
        if inner is None:
            continue
        visible.add((inner.x, inner.y))
        inner_height = _height(inner, terrains)
        for outer_direction, (ox, oy) in enumerate(DIRECTIONS):
            if inner_direction != outer_direction and inner_direction % 2 == outer_direction % 2 == 0:
                continue
            outer = world.tile_at(inner.x + ox, inner.y + oy)
            if outer is None:
                continue
            outer_height = _height(outer, terrains)
            if (inner.base_terrain in (11, 12, 13)
                    or outer_height >= 2 and inner_height + 2 <= outer_height
                    or outer_height + 1 <= unit_height and inner_height + 2 <= unit_height):
                visible.add((outer.x, outer.y))
    return visible


def empty_tile_knowledge() -> TileKnowledge:
    return TileKnowledge()


def update_visibility(world: WorldMap, cities: Sequence[City], units: Sequence[Unit], rules: RuleCatalog,
                      ownership: Mapping[Point, int], knowledge: dict[int, TileKnowledge],
                      *, radar_radius: int | None = None, only_owner: int | None = None) -> dict[int, TileKnowledge]:
    if radar_radius is None:
        radar_radius = rules.global_rules[0].radar_tile_visibility if rules.global_rules else 2
    cities_by_id = {city.id: city for city in cities}
    owners = list(knowledge) if only_owner is None else [only_owner]
    visible: dict[int, set[Point]] = {owner: set() for owner in owners}
    occupied: dict[tuple[int, Point], bool] = {}
    for unit in units:
        if unit.transported_by is not None or (only_owner is not None and unit.owner != only_owner):
            continue
        if unit.owner not in visible:
            raise ValueError(f"Missing tile knowledge for unit owner {unit.owner}")
        key = (unit.owner, (unit.x, unit.y))
        occupied[key] = occupied.get(key, False) or bool(rules.units[unit.prototype].abilities & UnitAbility.RADAR)
    if occupied and radar_radius < 0:
        raise ValueError("Radar radius must be nonnegative")
    terrain_heights = tuple(terrain.sight_height for terrain in rules.terrains)
    sight_cache = world.unit_sight_cache
    empty_heights: tuple[int | None, ...] = ()
    for (owner, point), radar in occupied.items():
        sight_key: UnitSightKey = (point, radar_radius, empty_heights) if radar else (point, None, terrain_heights)
        unit_tiles = sight_cache.get(sight_key)
        if unit_tiles is None:
            center = world.tile_at(*point)
            if center is None:
                raise ValueError(f"Unit is outside the map at {point}")
            unit_tiles = frozenset(unit_sight(world, center, radar=radar, radar_radius=radar_radius,
                                             terrains=rules.terrains))
            sight_cache[sight_key] = unit_tiles
        sight = visible[owner]
        observed: frozenset[Point] = unit_tiles
        sight.update(observed)
        visible[owner] = sight
    for point, city_id in ownership.items():
        owner = cities_by_id[city_id].owner
        if only_owner is not None and owner != only_owner:
            continue
        center = world.tile_at(*point)
        if center is None:
            raise ValueError(f"Owned tile is outside the map at {point}")
        sight = visible[owner]
        sight.add(point)
        # Units supply their own LOS on occupied territory, as in TileKnowledge.
        if (owner, point) not in occupied:
            sight.update((neighbor.x, neighbor.y) for neighbor in world.neighbors(center))
        visible[owner] = sight
    for tile in world.outposts:
        point = (tile.x, tile.y)
        claim = ownership.get(point)
        territory_owner = cities_by_id[claim].owner if claim is not None else None
        outpost_owner = tile.installation_owner if tile.installation_owner is not None else territory_owner
        if outpost_owner is None or outpost_owner not in visible or territory_owner not in (None, outpost_owner):
            continue
        radius = 4 if tile.overlay_terrain == 6 else 3 if tile.overlay_terrain == 5 else 2
        sight = visible[outpost_owner]
        sight.update(unit_sight(world, tile, radar=True, radar_radius=radius))
        visible[outpost_owner] = sight
    for owner, sight in visible.items():
        refreshed = replace(knowledge[owner])
        refreshed.visible = set(sight)
        refreshed = refreshed.reveal(world, sight)
        knowledge[owner] = refreshed
    return knowledge
