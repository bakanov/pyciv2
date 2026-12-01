"""Forest, marsh, and relief sprite planning with legacy deterministic variants."""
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


def hill_connection(first: int, second: int, seed: int, probability: float = 0.7) -> bool:
    value = _mul32((seed & MASK) ^ min(first, second), 0x85EBCA6B)
    value = _mul32(value ^ max(first, second), 0xC2B2AE35)
    value = _mul32(value ^ 0x879, 0x9E3779B9)
    return _finish(value) / MASK < probability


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


def feature_sprite(world: WorldMap, tile: Tile, seed: int,
                   known_terrain: Mapping[tuple[int, int], int] | None = None) -> FeatureSprite | None:
    terrain = tile.overlay_terrain
    if terrain == 2 and tile.bonus_grassland:
        column = tile_random(tile_id(world, tile), seed, 3, 0x5F3)
        return FeatureSprite('terrain.tnt', column, 3, 64, -32, 99)
    if terrain not in (5, 6, 7, 8, 9, 10):
        return None
    neighbors = []
    for dx, dy in EDGES:
        neighbors.append(world.tile_at(tile.x + dx, tile.y + dy))
    if known_terrain is not None:
        known = known_terrain
        neighbors = [replace(n, overlay_terrain=known.get((n.x, n.y), n.base_terrain))
                     if n is not None else None for n in neighbors]
    large = all(n is not None and not is_water(n) and n.overlay_terrain not in HILLY for n in neighbors)
    identifier = tile_id(world, tile)
    if terrain in (7, 8):
        key, columns, maximum, salt = "", 0, 1, 0
        if terrain == 8:
            key = 'terrain.jungle.' + ('large' if large else 'small')
            columns, maximum, salt = (4, 8, 0x542) if large else (6, 12, 0xB653)
        elif tile.bonuses & (1 << 5):
            ground = 'forest' if tile.base_terrain == 2 else 'plains' if tile.base_terrain == 1 else 'tundra'
            key = 'terrain.pine.' + ground
            columns, maximum, salt = 6, 12, 0xC99
        else:
            ground = '' if tile.base_terrain == 2 else 'plains.' if tile.base_terrain == 1 else 'tundra.'
            key = 'terrain.forest.' + ground + ('large' if large else 'small')
            columns, maximum, salt = (4, 8, 0xA45) if large else (5, 10, 0x133)
        variant = tile_random(identifier, seed, maximum, salt)
        return FeatureSprite(key, variant % columns, variant // columns, 88, -56, 0)
    if terrain == 9:
        variant = tile_random(identifier, seed, 8 if large else 18, 0x332 if large else 0xB52)
        # Preserve the original mixed large/small marsh atlas ordering.
        small = variant >= 8
        column = variant % (5 if small else 4)
        row = int(variant >= (13 if small else 4))
        return FeatureSprite('terrain.marsh.' + ('small' if small else 'large'), column, row, 88, -44, 1)
    index = sum(1 << i for i, neighbor in enumerate(neighbors)
                if neighbor is not None and neighbor.overlay_terrain in HILLY
                and hill_connection(identifier, tile_id(world, neighbor), seed))
    vegetation = 'base'
    types = [n.overlay_terrain if n is not None else -1 for n in neighbors]
    forest, jungle = types.count(7), types.count(8)
    if all(t in HILLY or t in (7, 8) for t in types) and forest + jungle:
        vegetation = ('forest' if forest > jungle else 'jungle' if jungle > forest
                      else 'forest' if tile_random(identifier, seed, 2, 0x7D4) else 'jungle')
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


def feature_draws(world: WorldMap, camera: MapCamera, seed: int,
                  known: set[tuple[int, int]] | None = None,
                  *, known_terrain: Mapping[tuple[int, int], int] | None = None) -> list[FeatureDraw]:
    result = []
    for tile, x, y in camera.visible_tiles(world):
        if known is not None and (tile.x, tile.y) not in known:
            continue
        if known_terrain is not None:
            known_map = known_terrain
            tile = replace(tile, overlay_terrain=known_map.get((tile.x, tile.y), tile.overlay_terrain))
        sprite = feature_sprite(world, tile, seed, known_terrain)
        if sprite is not None:
            sx, sy = camera.screen_position(x, y)
            result.append(FeatureDraw(sprite, sx - 64 * camera.zoom, sy + sprite.offset_y * camera.zoom))
    return sorted(result, key=lambda draw: draw.sprite.layer)
