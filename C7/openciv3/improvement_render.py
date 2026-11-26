"""Terrain improvement drawing from last-seen improvements."""
from collections.abc import Mapping
from dataclasses import dataclass

from .map_view import MapCamera
from .terrain_features import tile_id, tile_random
from .world import Overlay, WorldMap

Point = tuple[int, int]
# Road atlas bits run clockwise starting at northeast.
ROAD_DIRECTIONS = ((1, -1), (2, 0), (1, 1), (0, 2), (-1, 1), (-2, 0), (-1, -1), (0, -2))
DAMAGE_DIRECTIONS = ((-1, -1), (1, -1), (1, 1), (-1, 1))
IRRIGATION_DIRECTIONS = ((-1, -1), (1, -1), (-1, 1), (1, 1))
_DEFAULT_DRAW_ORDER = {
    'irrigation': 0, 'road': 1, 'railroad': 1, 'mine': 2, 'ruins': 2,
    'craters': 5, 'barricade': 6, 'fortress': 6, 'airfield': 7, 'outpost': 7,
    'radarTower': 7, 'barbarianCamp': 8, 'pollution': 10,
}


def _city_connections(world: WorldMap, network: set[Point], cities: set[Point]) -> set[Point]:
    result = set(network)
    pending = list(network)
    while pending:
        tile = world.tile_at(*pending.pop())
        if tile is None:
            continue
        for neighbor in world.neighbors(tile):
            point = (neighbor.x, neighbor.y)
            if point in cities and point not in result:
                result.add(point)
                pending.append(point)
    return result


def connection_mask(world: WorldMap, point: Point, network: set[Point],
                    directions: tuple[Point, ...] = ROAD_DIRECTIONS) -> int:
    return sum(1 << bit for bit, (dx, dy) in enumerate(directions)
               if (tile := world.tile_at(point[0] + dx, point[1] + dy)) is not None
               and (tile.x, tile.y) in network)


@dataclass(frozen=True)
class ImprovementDraw:
    texture: str
    source: tuple[int, int, int, int]
    x: float
    y: float


def improvement_draws(world: WorldMap, camera: MapCamera, seed: int,
                      snapshots: Mapping[Point, Overlay], cities: set[Point],
                      *, ruins: frozenset[Point] = frozenset(),
                      show_installations: bool = True,
                      draw_order: tuple[tuple[str, int], ...] = ()) -> list[ImprovementDraw]:
    known_cities = cities & snapshots.keys()
    roads = _city_connections(world, {p for p, flags in snapshots.items() if flags & Overlay.ROAD}, known_cities)
    railroads = {p for p, flags in snapshots.items() if flags & Overlay.RAILROAD}
    land_routes = roads | railroads
    road_only = roads - railroads
    irrigation = {p for p, flags in snapshots.items() if flags & Overlay.IRRIGATION}
    damage_networks = {flag: {p for p, flags in snapshots.items() if flags & flag}
                       for flag in (Overlay.POLLUTION, Overlay.CRATERS)}
    layer_order = _DEFAULT_DRAW_ORDER | dict(draw_order)
    result: list[ImprovementDraw] = []
    for tile, x, y in camera.visible_tiles(world):
        point = (tile.x, tile.y)
        flags = snapshots.get(point, Overlay(0))
        sx, sy = camera.screen_position(x, y)
        layers: list[tuple[int, ImprovementDraw]] = []

        def append(key: str, index: int = 0, columns: int = 1, *, layer: str = '') -> None:
            order = layer_order[layer or key.partition('.')[0]]
            layers.append((order, ImprovementDraw('terrain_improvements.' + key,
                (index % columns * 128, index // columns * 64, 128, 64),
                sx - 64 * camera.zoom, sy - 32 * camera.zoom)))
        if flags & Overlay.IRRIGATION:
            ground = {0: 'desert', 1: 'plains', 4: 'tundra'}.get(tile.base_terrain, 'grass')
            append('irrigation.' + ground, connection_mask(world, point, irrigation, IRRIGATION_DIRECTIONS), 4)
        if flags & Overlay.RAILROAD:
            # Rail replaces the road layer, except for branches to road-only neighbors.
            road_mask = connection_mask(world, point, road_only)
            if road_mask:
                append('road', road_mask, 16)
            rail_mask = connection_mask(world, point, railroads)
            if rail_mask == 255:
                variant = tile_random(tile_id(world, tile), seed, 17, 0x31C)
                if variant:
                    rail_mask = 255 + variant
            append('railroad', rail_mask, 16)
        elif flags & Overlay.ROAD:
            append('road', connection_mask(world, point, land_routes), 16)
        if flags & Overlay.MINE:
            append('mine')
        if point in ruins:
            variant = tile_random(tile_id(world, tile), seed, 3, 0x054F)
            layers.append((layer_order['ruins'],
                           ImprovementDraw('terrain_improvements.ruins', (variant * 167, 0, 167, 95),
                                           sx - 83.5 * camera.zoom, sy - 47.5 * camera.zoom)))
        def damage(flag: Overlay, key: str, salt: int) -> None:
            if flags & flag:
                mask = connection_mask(world, point, damage_networks[flag], DAMAGE_DIRECTIONS)
                index = mask + 9 if mask else tile_random(tile_id(world, tile), seed, 10, salt)
                append(key, index, 5)
        damage(Overlay.CRATERS, 'craters', 0x24A5)
        if flags & Overlay.BARRICADE:
            append('barricade')
        elif flags & Overlay.FORTRESS:
            append('fortress')
        if show_installations:
            for flag, row, layer in ((Overlay.AIRFIELD, 0, 'airfield'), (Overlay.OUTPOST, 1, 'outpost'),
                                     (Overlay.RADAR_TOWER, 3, 'radarTower')):
                if flags & flag:
                    append('installations', row * 3, 3, layer=layer)
        if flags & Overlay.BARBARIAN_CAMP:
            layers.append((layer_order['barbarianCamp'],
                           ImprovementDraw('terrain.barbarian_camp', (0, 0, 128, 64),
                                           sx - 64 * camera.zoom, sy - 32 * camera.zoom)))
        damage(Overlay.POLLUTION, 'pollution', 0x11C8)
        result.extend(draw for _, draw in sorted(layers, key=lambda entry: entry[0]))
    return result
