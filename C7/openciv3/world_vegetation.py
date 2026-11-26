"""Climate-dependent vegetation for generated worlds, independent of Godot."""
from dataclasses import dataclass, replace
from enum import Enum

from strategy.height_map import HeightMap
from .hydrology import is_water
from strategy.random import MapRandom, seed32
from .world import WorldMap
from .world_elevation import HILLS, MOUNTAINS, VOLCANO

FOREST, JUNGLE, MARSH = 7, 8, 9
PINE = 1 << 5


class Climate(Enum):
    ARID = 'Arid'
    NORMAL = 'Normal'
    WET = 'Wet'


@dataclass(frozen=True)
class VegetationRules:
    # Base-terrain permissions from the original civ3 ruleset. Callers can
    # supply a mod's permissions without loading Lua or changing generation.
    forest: frozenset[int] = frozenset((1, 2, 3))
    jungle: frozenset[int] = frozenset((2,))
    marsh: frozenset[int] = frozenset((2,))


_BANDS = {
    Climate.ARID: (20, 70, 10, 20, 56),
    Climate.NORMAL: (23, 65, 20, 28, 58),
    Climate.WET: (30, 60, 30, 35, 60),
}


def add_vegetation(world: WorldMap, climate: Climate,
                   rules: VegetationRules = VegetationRules()) -> WorldMap:
    if climate not in _BANDS:
        raise ValueError('Unknown climate')
    latitude_limit, forest_low, forest_probability, jungle_high, marsh_high = _BANDS[climate]
    heights = HeightMap(seed32(world.seed + 0xabcde), world.width, world.height, .3)
    forest_low, forest_high = heights.find_sea_level(forest_low), heights.find_sea_level(93)
    jungle_low, jungle_high = heights.find_sea_level(15), heights.find_sea_level(jungle_high)
    marsh_low, marsh_high = heights.find_sea_level(55), heights.find_sea_level(marsh_high)
    random = MapRandom(seed32(world.seed + 0xe5ab))
    tiles = list(world.tiles)
    for index, tile in enumerate(tiles):
        if is_water(tile) or tile.overlay_terrain in (HILLS, MOUNTAINS, VOLCANO):
            continue
        height = heights.get_height(tile.x, tile.y)
        latitude = abs(90.0 - tile.y / (world.height - 1.0) * 180.0)
        # Keep the legacy short-circuit order: even an ineligible base terrain
        # consumes the forest roll when it lies in the forest moisture band.
        if (forest_low <= height < forest_high and random.next(100) < forest_probability
                and tile.base_terrain in rules.forest):
            pine = tile.base_terrain == 3 or random.next_double() > .6
            tiles[index] = replace(tile, overlay_terrain=FOREST,
                                   bonuses=tile.bonuses | (PINE if pine else 0))
        elif (jungle_low <= height < jungle_high and latitude < latitude_limit
              and tile.base_terrain in rules.jungle):
            tiles[index] = replace(tile, overlay_terrain=JUNGLE)
        elif marsh_low <= height < marsh_high and tile.base_terrain in rules.marsh:
            tiles[index] = replace(tile, overlay_terrain=MARSH)
    return replace(world, tiles=tuple(tiles))
