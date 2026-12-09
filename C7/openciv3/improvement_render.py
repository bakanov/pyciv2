"""Terrain improvement drawing from last-seen improvements."""
from collections.abc import Mapping
from dataclasses import dataclass

from .map_view import MapCamera
from .terrain_features import tile_id, tile_random
from .world import ROAD_SURFACES, Overlay, WorldMap

Point = tuple[int, int]
# Road atlas bits run clockwise starting at northeast.
ROAD_DIRECTIONS = ((1, -1), (2, 0), (1, 1), (0, 2), (-1, 1), (-2, 0), (-1, -1), (0, -2))
COBBLESTONE_TEXTURE = 'res://native/merchant_art/cobblestone.pcx'
DAMAGE_DIRECTIONS = ((-1, -1), (1, -1), (1, 1), (-1, 1))
IRRIGATION_DIRECTIONS = ((-1, -1), (1, -1), (-1, 1), (1, 1))
_DEFAULT_DRAW_ORDER = {
    'irrigation': 0, 'road': 1, 'cobblestone': 1, 'railroad': 1, 'mine': 2, 'ruins': 2,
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
                    directions: tuple[Point, ...] = ((1, -1), (2, 0), (1, 1), (0, 2),
                                                     (-1, 1), (-2, 0), (-1, -1), (0, -2))) -> int:
    return sum(1 << bit for bit, (dx, dy) in enumerate(directions)
               if (tile := world.tile_at(point[0] + dx, point[1] + dy)) is not None
               and (tile.x, tile.y) in network)


@dataclass(frozen=True)
class ImprovementDraw:
    texture: str
    source: tuple[int, int, int, int]
    x: float
    y: float


def _append_improvement(layers: list[tuple[int, ImprovementDraw]], layer_order: dict[str, int],
                        sx: float, sy: float, zoom: float, key: str, index: int = 0, columns: int = 1,
                        *, layer: str = '') -> list[tuple[int, ImprovementDraw]]:
    order = layer_order[layer or key.split('.')[0]]
    texture = COBBLESTONE_TEXTURE if key == 'cobblestone' else 'terrain_improvements.' + key
    layers.append((order, ImprovementDraw(texture,
        (index % columns * 128, index // columns * 64, 128, 64), sx - 64 * zoom, sy - 32 * zoom)))
    return layers


def improvement_draws(world: WorldMap, camera: MapCamera, seed: int,
                      snapshots: Mapping[Point, Overlay], cities: set[Point],
                      *, ruins: frozenset[Point] = frozenset(),
                      show_installations: bool = True,
                      draw_order: tuple[tuple[str, int], ...] = ()) -> list[ImprovementDraw]:
    known_cities = {point for point in cities if point in snapshots}
    roads = _city_connections(world, {p for p, flags in snapshots.items() if flags & ROAD_SURFACES}, known_cities)
    railroads = {p for p, flags in snapshots.items() if flags & Overlay.RAILROAD}
    land_routes = roads | railroads
    road_only = roads - railroads
    irrigation = {p for p, flags in snapshots.items() if flags & Overlay.IRRIGATION}
    damage_networks = {flag: {p for p, flags in snapshots.items() if flags & flag}
                       for flag in (Overlay.POLLUTION, Overlay.CRATERS)}
    layer_order = dict(_DEFAULT_DRAW_ORDER)
    for key, order in draw_order:
        layer_order[key] = order
    result: list[ImprovementDraw] = []
    for tile, x, y in camera.visible_tiles(world):
        point = (tile.x, tile.y)
        flags = snapshots.get(point, Overlay(0))
        sx, sy = camera.screen_position(x, y)
        layers: list[tuple[int, ImprovementDraw]] = []

        if flags & Overlay.IRRIGATION:
            ground = {0: 'desert', 1: 'plains', 4: 'tundra'}.get(tile.base_terrain, 'grass')
            mask = connection_mask(world, point, irrigation, IRRIGATION_DIRECTIONS)
            layers = _append_improvement(layers, layer_order, sx, sy, camera.zoom,
                                         'irrigation.' + ground, mask, 4)
        if flags & Overlay.RAILROAD:
            # Rail replaces the road layer, except for branches to road-only neighbors.
            road_mask = connection_mask(world, point, road_only)
            if road_mask:
                layers = _append_improvement(layers, layer_order, sx, sy, camera.zoom, 'road', road_mask, 16)
            rail_mask = connection_mask(world, point, railroads)
            if rail_mask == 255:
                variant = tile_random(tile_id(world, tile), seed, 17, 0x31C)
                if variant:
                    rail_mask = 255 + variant
            layers = _append_improvement(layers, layer_order, sx, sy, camera.zoom, 'railroad', rail_mask, 16)
        elif flags & Overlay.COBBLESTONE_ROAD:
            mask = connection_mask(world, point, land_routes)
            layers = _append_improvement(layers, layer_order, sx, sy, camera.zoom, 'cobblestone', mask, 16)
        elif flags & Overlay.ROAD:
            mask = connection_mask(world, point, land_routes)
            layers = _append_improvement(layers, layer_order, sx, sy, camera.zoom, 'road', mask, 16)
        if flags & Overlay.MINE:
            layers = _append_improvement(layers, layer_order, sx, sy, camera.zoom, 'mine')
        if point in ruins:
            variant = tile_random(tile_id(world, tile), seed, 3, 0x054F)
            layers.append((layer_order['ruins'],
                           ImprovementDraw('terrain_improvements.ruins', (variant * 167, 0, 167, 95),
                                           sx - 83.5 * camera.zoom, sy - 47.5 * camera.zoom)))
        if flags & Overlay.CRATERS:
            mask = connection_mask(world, point, damage_networks[Overlay.CRATERS], DAMAGE_DIRECTIONS)
            index = mask + 9 if mask else tile_random(tile_id(world, tile), seed, 10, 0x24A5)
            layers = _append_improvement(layers, layer_order, sx, sy, camera.zoom, 'craters', index, 5)
        if flags & Overlay.BARRICADE:
            layers = _append_improvement(layers, layer_order, sx, sy, camera.zoom, 'barricade')
        elif flags & Overlay.FORTRESS:
            layers = _append_improvement(layers, layer_order, sx, sy, camera.zoom, 'fortress')
        if show_installations:
            for flag, row, layer in ((Overlay.AIRFIELD, 0, 'airfield'), (Overlay.OUTPOST, 1, 'outpost'),
                                     (Overlay.RADAR_TOWER, 3, 'radarTower')):
                if flags & flag:
                    layers = _append_improvement(layers, layer_order, sx, sy, camera.zoom,
                                                 'installations', row * 3, 3, layer=layer)
        if flags & Overlay.BARBARIAN_CAMP:
            layers.append((layer_order['barbarianCamp'],
                           ImprovementDraw('terrain.barbarian_camp', (0, 0, 128, 64),
                                           sx - 64 * camera.zoom, sy - 32 * camera.zoom)))
        if flags & Overlay.POLLUTION:
            mask = connection_mask(world, point, damage_networks[Overlay.POLLUTION], DAMAGE_DIRECTIONS)
            index = mask + 9 if mask else tile_random(tile_id(world, tile), seed, 10, 0x11C8)
            layers = _append_improvement(layers, layer_order, sx, sy, camera.zoom, 'pollution', index, 5)
        result.extend(draw for _, draw in sorted(layers, key=lambda entry: entry[0]))
    return result
