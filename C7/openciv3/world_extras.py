"""Bonus grassland and initial barbarian camps for generated worlds."""
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace

from strategy.grid_geometry import distance
from .world_grid import within_rank
from .hydrology import is_water
from strategy.random import MapRandom, seed32, shuffled_indices
from .rules import Resource, ResourceKind
from .world import Overlay, WorldMap


def add_bonus_grassland(world: WorldMap) -> WorldMap:
    random = MapRandom(seed32(world.seed + 0x7361))
    order = list(range(len(world.tiles)))
    order = shuffled_indices(random, order)
    tiles = list(world.tiles)
    for index in order:
        tile = tiles[index]
        if tile.base_terrain != 2 or random.next(100) >= 25:
            continue
        if tile.resource >= 0 or tile.overlay_terrain in (5, 6, 10):
            continue
        tiles[index] = replace(tile, bonuses=tile.bonuses | 1)
    return replace(world, tiles=tuple(tiles))


def add_barbarian_camps(world: WorldMap, resources: Sequence[Resource], activity: int,
                        starts: Sequence[tuple[int, int]], *, camp_rank: int = 2) -> WorldMap:
    if activity not in (-1, 0, 1, 2, 3) or camp_rank < 0 or any(t.continent < 0 for t in world.tiles):
        raise ValueError('Invalid barbarian settings or missing continent labels')
    start_tiles = [world.tile_at(x, y) for x, y in starts]
    if any(t is None for t in start_tiles):
        raise ValueError('Starting location is outside the map')
    baseline = sum(not is_water(t) for t in world.tiles) // 100
    maximum = 0 if activity == -1 else round(baseline * (1.25 if activity == 2 else 1.5 if activity == 3 else 1))
    random = MapRandom(seed32(world.seed + 0xba7b5))
    order = list(range(len(world.tiles)))
    order = shuffled_indices(random, order)
    sizes = Counter(t.continent for t in world.tiles)
    camps = {(t.x, t.y) for t in world.tiles if t.overlays & Overlay.BARBARIAN_CAMP}
    added: set[tuple[int, int]] = set()
    for index in order:
        if len(added) >= maximum:
            break
        tile = world.tiles[index]
        if is_water(tile) or tile.overlay_terrain in (6, 10) or sizes[tile.continent] < 15:
            continue
        if tile.resource >= 0 and resources[tile.resource].kind in (ResourceKind.LUXURY, ResourceKind.STRATEGIC):
            continue
        if any((n.x, n.y) in camps for n in within_rank(world, tile, camp_rank)):
            continue
        if any(start is not None and distance(world, tile, start) < 6 for start in start_tiles):
            continue
        camps.add((tile.x, tile.y))
        added.add((tile.x, tile.y))
    return replace(world, tiles=tuple(replace(t, overlays=t.overlays | Overlay.BARBARIAN_CAMP)
                                     if (t.x, t.y) in added else t for t in world.tiles))
