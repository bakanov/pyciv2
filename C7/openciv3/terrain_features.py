"""Select forest, marsh, and relief sprites from the original terrain sheets."""
from collections.abc import Mapping
from dataclasses import dataclass, replace

from .hydrology import is_water
from .map_view import MapCamera
from .world import Tile, WorldMap

MASK = 0xFFFFFFFF
HILLY = (5, 6, 10)
EDGES = ((-1, -1), (1, -1), (-1, 1), (1, 1))


def _mul32(first: int, second: int) -> int:
    low = (first & 0xFFFF) * (second & MASK)
    high = ((first >> 16) & 0xFFFF) * (second & 0xFFFF)
    return (low + (high << 16)) & MASK


def _finish(value: int) -> int:
    value = _mul32(value ^ (value >> 16), 0x85EBCA6B)
    value = _mul32(value ^ (value >> 13), 0xC2B2AE35)
    return value ^ (value >> 16)


def tile_random(identifier: int, seed: int, maximum: int, offset: int = 0) -> int:
    if maximum <= 0:
        raise ValueError("Random maximum must be positive")
    value = _mul32((seed & MASK) ^ (identifier & MASK), 0x85EBCA6B)
    value = _mul32(value ^ (offset & MASK), 0x9E3779B9)
    return _finish(value) % maximum


def tile_id(world: WorldMap, tile: Tile) -> int:
    # BIQ import creates tile-1, tile-2, ... in staggered row order.
    return tile.y * (world.width // 2) + tile.x // 2 + 1


@dataclass(frozen=True)
class FeatureSprite:
    texture: str
    column: int
    row: int
    height: int
    offset_y: int
    layer: int


def feature_sprite(world: WorldMap, tile: Tile,
                   known_terrain: Mapping[tuple[int, int], int] | None = None) -> FeatureSprite | None:
    terrain = tile.overlay_terrain
    if terrain == 2 and tile.bonus_grassland:
        return FeatureSprite('terrain.tnt', 0, 3, 64, -32, 3)
    if terrain not in (5, 6, 7, 8, 9, 10):
        return None
    neighbors: list[Tile | None] = []
    for dx, dy in EDGES:
        neighbors.append(world.tile_at(tile.x + dx, tile.y + dy))
    small = any(neighbor is not None and is_water(neighbor) for neighbor in neighbors)
    size = 'small' if small else 'large'
    row = tile.y % 2
    if terrain in (7, 8):
        key = ""
        columns = 0
        if terrain == 8:
            key = 'terrain.jungle.' + size
            columns = 6 if small else 4
        elif tile.bonuses & (1 << 5):
            ground = 'forest' if tile.base_terrain == 2 else 'plains' if tile.base_terrain == 1 else 'tundra'
            key = 'terrain.pine.' + ground
            columns = 6
        else:
            ground = '' if tile.base_terrain == 2 else 'plains.' if tile.base_terrain == 1 else 'tundra.'
            key = 'terrain.forest.' + ground + size
            columns = 5 if small else 4
        return FeatureSprite(key, tile.x % columns, row, 88, -56, 0)
    if terrain == 9:
        return FeatureSprite('terrain.marsh.' + size, tile.x % (5 if small else 4), row, 88, -32, 1)

    types = [-1 if neighbor is None else neighbor.overlay_terrain if known_terrain is None
             else known_terrain.get((neighbor.x, neighbor.y), neighbor.base_terrain) for neighbor in neighbors]
    index = sum(1 << i for i, neighbor_terrain in enumerate(types) if neighbor_terrain in HILLY)
    vegetation = 'base'
    forest, jungle = types.count(7), types.count(8)
    if all(t in HILLY or t in (7, 8) for t in types) and forest + jungle:
        vegetation = 'forest' if forest > jungle or (forest == jungle and tile.x % 2 == 0) else 'jungle'
    kind = {5: 'hill', 6: 'mountain', 10: 'volcano'}[terrain]
    if terrain == 6 and tile.bonuses & (1 << 4):
        vegetation = 'snow'
    return FeatureSprite(f'terrain.{kind}.{vegetation}', index % 4, index // 4,
                         72 if terrain == 5 else 88, -40 if terrain == 5 else -56, 2)


@dataclass(frozen=True)
class FeatureDraw:
    sprite: FeatureSprite
    x: float
    y: float


def feature_draws(world: WorldMap, camera: MapCamera,
                  known: set[tuple[int, int]] | None = None,
                  *, known_terrain: Mapping[tuple[int, int], int] | None = None) -> list[FeatureDraw]:
    result = []
    for tile, x, y in camera.visible_tiles(world):
        if known is not None and (tile.x, tile.y) not in known:
            continue
        if known_terrain is not None:
            tile = replace(tile, overlay_terrain=known_terrain.get((tile.x, tile.y), tile.overlay_terrain))
        sprite = feature_sprite(world, tile, known_terrain)
        if sprite is not None:
            sx, sy = camera.screen_position(x, y)
            result.append(FeatureDraw(sprite, sx - 64 * camera.zoom, sy + sprite.offset_y * camera.zoom))
    return sorted(result, key=lambda draw: draw.sprite.layer)
