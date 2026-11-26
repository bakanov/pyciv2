"""Age-dependent hill, mountain and volcano bands for generated worlds."""
from dataclasses import replace
from enum import IntEnum

from strategy.height_map import HeightMap
from .hydrology import is_water
from strategy.random import MapRandom, seed32
from .world import WorldMap

HILLS, MOUNTAINS, VOLCANO = 5, 6, 10


class WorldAge(IntEnum):
    THREE_BILLION = 3
    FOUR_BILLION = 4
    FIVE_BILLION = 5


_BANDS = {
    WorldAge.THREE_BILLION: (15, 30, 60, 75, 5),
    WorldAge.FOUR_BILLION: (20, 30, 65, 75, 3),
    WorldAge.FIVE_BILLION: (23, 30, 68, 75, 1),
}


def add_elevation(world: WorldMap, age: WorldAge) -> WorldMap:
    if age not in _BANDS:
        raise ValueError('Unknown world age')
    heights = HeightMap(seed32(world.seed + 0xfeed), world.width, world.height, .2)
    random = MapRandom(seed32(world.seed + 0xface))
    hill_low, hill_high, mountain_low, mountain_high, volcano_percent = _BANDS[age]
    hill_low, hill_high = heights.find_sea_level(hill_low), heights.find_sea_level(hill_high)
    mountain_low, mountain_high = heights.find_sea_level(mountain_low), heights.find_sea_level(mountain_high)
    tiles = list(world.tiles)
    for index, tile in enumerate(tiles):
        if is_water(tile):
            continue
        height = heights.get_height(tile.x, tile.y)
        if hill_low <= height < hill_high:
            tiles[index] = replace(tile, overlay_terrain=HILLS)
        elif mountain_low <= height < mountain_high:
            # Read already updated neighbors, preserving the original row order.
            nearby_volcano = any(tiles[n.y * (world.width // 2) + n.x // 2].overlay_terrain == VOLCANO
                                 for n in world.neighbors(tile))
            terrain = VOLCANO if random.next(100) < volcano_percent and not nearby_volcano else MOUNTAINS
            tiles[index] = replace(tile, overlay_terrain=terrain)
    return replace(world, tiles=tuple(tiles))
