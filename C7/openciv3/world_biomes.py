"""Random-walk biome regions and temperature-driven terrain assignment."""
from dataclasses import replace
from enum import Enum

from strategy.height_map import HeightMap
from .hydrology import is_water
from strategy.random import MapRandom, seed32, shuffled_indices, shuffled_points
from .world import Tile, WorldMap
from .world_elevation import HILLS, MOUNTAINS, VOLCANO
from .world_vegetation import Climate

DESERT, PLAINS, GRASSLAND, TUNDRA = 0, 1, 2, 3
_HILLY = (HILLS, MOUNTAINS, VOLCANO)


class Temperature(Enum):
    COOL = 'Cool'
    TEMPERATE = 'Temperate'
    WARM = 'Warm'


_BANDS = {
    Temperature.COOL: (45, 70, 30, 60),
    Temperature.TEMPERATE: (59, 77, 35, 65),
    Temperature.WARM: (66, 83, 40, 70),
}


def split_regions(world: WorldMap) -> tuple[int, ...]:
    """Return row-ordered region IDs; water and elevated tiles retain -1."""
    random = MapRandom(seed32(world.seed + 0xba11))
    order = list(range(len(world.tiles)))
    order = shuffled_indices(random, order)
    regions = [-1] * len(world.tiles)
    eligible = [not is_water(t) and t.overlay_terrain not in _HILLY for t in world.tiles]

    def index(tile: Tile) -> int:
        return tile.y * (world.width // 2) + tile.x // 2

    def available(tile: Tile | None) -> bool:
        return tile is not None and eligible[index(tile)] and regions[index(tile)] == -1

    next_region = 0
    for start in order:
        if not eligible[start] or regions[start] != -1:
            continue
        current = world.tiles[start]
        walked: list[Tile] = []
        for _ in range(16):
            regions[index(current)] = next_region
            walked.append(current)
            directions = [(0, -2), (0, 2), (2, 0), (-2, 0)]
            directions = shuffled_points(random, directions)
            found = False
            for dx, dy in directions:
                neighbor = world.tile_at(current.x + dx, current.y + dy)
                if neighbor is not None and available(neighbor):
                    current = neighbor
                    found = True
                    break
            if not found:
                break
        # Delay assignment until every roll has been made. A tile bordering
        # multiple walk tiles gets multiple chances, as in the original method.
        expansion: list[int] = []
        for tile in walked:
            for neighbor in world.neighbors(tile):
                if available(neighbor) and random.next(100) < 50:
                    expansion.append(index(neighbor))
        for target in expansion:
            regions[target] = next_region
        next_region += 1

    for target in order:
        if not eligible[target]:
            continue
        tile = world.tiles[target]
        adjacent = [index(neighbor) for dx, dy in ((-1, -1), (-1, 1), (1, -1), (1, 1))
                    if (neighbor := world.tile_at(tile.x + dx, tile.y + dy)) is not None
                    and regions[index(neighbor)] != -1]
        if adjacent and not any(regions[n] == regions[target] for n in adjacent):
            regions[target] = regions[adjacent[random.next(len(adjacent))]]
    return tuple(regions)


def assign_biomes(world: WorldMap, regions: tuple[int, ...], temperature: Temperature,
                  climate: Climate) -> WorldMap:
    if temperature not in _BANDS or climate not in tuple(Climate):
        raise ValueError('Unknown temperature or climate')
    if len(regions) != len(world.tiles) or any(
            (region < 0) != (is_water(tile) or tile.overlay_terrain in _HILLY)
            for tile, region in zip(world.tiles, regions)):
        raise ValueError('Biome regions must cover exactly the non-elevated land')
    latitude_limit, tundra_low, plains_high, desert_high = _BANDS[temperature]
    heights = HeightMap(seed32(world.seed + 0xdad), world.width, world.height, .4)
    tundra_low, tundra_high = heights.find_sea_level(tundra_low), heights.find_sea_level(93)
    plains_low = heights.find_sea_level(15)
    plains_high = heights.find_sea_level(plains_high + (8 if climate == Climate.ARID else 0))
    desert_low = heights.find_sea_level(45)
    desert_high = heights.find_sea_level(desert_high + (5 if climate == Climate.ARID else 0))
    order = list(range(len(world.tiles)))
    order = shuffled_indices(MapRandom(seed32(world.seed + 0xba5e)), order)
    assignments: dict[int, int] = {}
    for index in order:
        region = regions[index]
        if region < 0 or region in assignments:
            continue
        tile = world.tiles[index]
        height = heights.get_height(tile.x, tile.y)
        latitude = abs(90.0 - tile.y / (world.height - 1.0) * 180.0)
        terrain = GRASSLAND
        if plains_low <= height < plains_high:
            terrain = PLAINS
        elif desert_low <= height < desert_high:
            terrain = DESERT
        elif tundra_low <= height < tundra_high and latitude > latitude_limit:
            terrain = TUNDRA
        assignments[region] = terrain
    tiles = [replace(tile, base_terrain=assignments[region], overlay_terrain=assignments[region])
             if region >= 0 else tile for tile, region in zip(world.tiles, regions)]
    # Tundra textures require grassland transitions to other flat land.
    for tile in tiles:
        if tile.base_terrain != TUNDRA:
            continue
        for neighbor in world.neighbors(tile):
            index = neighbor.y * (world.width // 2) + neighbor.x // 2
            current = tiles[index]
            if not is_water(current) and current.base_terrain != TUNDRA and current.overlay_terrain not in _HILLY:
                tiles[index] = replace(current, base_terrain=GRASSLAND, overlay_terrain=GRASSLAND)
    return replace(world, tiles=tuple(tiles))


def add_biomes(world: WorldMap, temperature: Temperature, climate: Climate) -> WorldMap:
    return assign_biomes(world, split_regions(world), temperature, climate)
