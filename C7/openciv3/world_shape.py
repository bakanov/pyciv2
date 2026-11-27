"""Initial landforms and continental shelves for the typed world generator.

These maps still need biomes, rivers, resources, starts and texture assignment
before they can be used as a playable generated world.
"""
from dataclasses import dataclass, replace
from enum import Enum

from strategy.height_map import HeightMap
from strategy.random import seed32
from .hydrology import is_water, land_strip
from .world import Overlay, Tile, WorldMap
from .world_size import WorldSize

GRASSLAND, COAST, SEA, OCEAN = 2, 11, 12, 13


class Landform(Enum):
    ARCHIPELAGO = 'Archipelago'
    CONTINENTS = 'Continents'
    PANGAEA = 'Pangaea'


_SCALE = {Landform.ARCHIPELAGO: .2, Landform.CONTINENTS: .05, Landform.PANGAEA: .02}


@dataclass(frozen=True)
class ShapeResult:
    world: WorldMap
    attempts: int
    accepted: bool


def label_continents(world: WorldMap) -> WorldMap:
    labels: dict[tuple[int, int], int] = {}
    identifier = 0
    for origin in world.tiles:
        point = origin.x, origin.y
        if point in labels:
            continue
        labels[point] = identifier
        pending = [origin]
        cursor = 0
        while cursor < len(pending):
            tile = pending[cursor]
            cursor += 1
            for neighbor in world.neighbors(tile):
                point = neighbor.x, neighbor.y
                if (point not in labels and is_water(neighbor) == is_water(tile)
                        and not land_strip(world, tile, neighbor)):
                    labels[point] = identifier
                    pending.append(neighbor)
        identifier += 1
    return replace(world, tiles=tuple(replace(tile, continent=labels[tile.x, tile.y]) for tile in world.tiles))


def from_heights(height: HeightMap, size: WorldSize, seed: int, ocean_coverage: int) -> WorldMap:
    if height.width % 2 or height.height % 2:
        raise ValueError('Generated staggered maps require even dimensions')
    if ocean_coverage not in (60, 70, 80):
        raise ValueError('Ocean coverage must be 60, 70 or 80 percent')
    shore = height.find_sea_level(ocean_coverage)
    medium = height.find_sea_level(int(ocean_coverage * .9))
    deep = height.find_sea_level(int(ocean_coverage * .7))
    tiles: list[Tile] = []
    for y in range(height.height):
        for x in range(y % 2, height.width, 2):
            value = height.get_height(x, y)
            terrain = GRASSLAND if value > shore else COAST if value > medium else SEA if value > deep else OCEAN
            tiles.append(Tile(x, y, -1, -1, -1, terrain, terrain, -1, 0, Overlay(0), 0, 0,
                              -1, -1, -1, False, 0, -1))
    world = WorldMap(height.width, height.height, height.wrap_x, height.wrap_y, False, seed,
                     size.civilization_count, size.civilization_distance, (), tuple(tiles), (), (), ())
    return label_continents(world)


def landmass_sizes(world: WorldMap) -> tuple[int, ...]:
    counts: dict[int, int] = {}
    for tile in world.tiles:
        if not is_water(tile):
            counts[tile.continent] = counts.get(tile.continent, 0) + 1
    return tuple(sorted(counts.values(), reverse=True))


def acceptable(world: WorldMap, landform: Landform, ocean_coverage: int) -> bool:
    sizes = landmass_sizes(world)
    if not sizes:
        return False
    expected_land = int(len(world.tiles) * (1 - ocean_coverage / 100.0))
    polar = sum(not is_water(tile) and (tile.y <= .1 * world.height or tile.y >= .9 * world.height)
                for tile in world.tiles)
    if landform is Landform.CONTINENTS:
        return len(sizes) >= 3 and sizes[0] <= 1.3 * sizes[1] and polar <= .1 * expected_land
    if landform is Landform.PANGAEA:
        return sizes[0] >= .8 * expected_land and polar <= .2 * expected_land
    return (len(sizes) >= world.civilization_count * 1.2 and sizes[0] <= 81 * 3
            and sum(size // 81 for size in sizes) >= world.civilization_count
            and sum(size // 81 > 1 for size in sizes) <= world.civilization_count * .4)


def continental_shelf(world: WorldMap) -> WorldMap:
    # Two passes match the legacy in-place updates: first coast, then sea.
    coast = replace(world, tiles=tuple(
        replace(tile, base_terrain=COAST, overlay_terrain=COAST)
        if tile.base_terrain in (SEA, OCEAN) and any(not is_water(n) for n in world.neighbors(tile))
        else tile for tile in world.tiles))
    return replace(coast, tiles=tuple(
        replace(tile, base_terrain=SEA, overlay_terrain=SEA)
        if tile.base_terrain == OCEAN and any(n.base_terrain == COAST for n in coast.neighbors(tile))
        else tile for tile in coast.tiles))


def generate_shape(size: WorldSize, seed: int, landform: Landform, ocean_coverage: int,
                   *, max_attempts: int = 30) -> ShapeResult:
    width, height = size.width - size.width % 2, size.height - size.height % 2
    # Shape-only callers can generate terrain without placing civilizations.
    if width < 2 or height < 2 or size.civilization_count < 0 or max_attempts < 1:
        raise ValueError('Invalid world size, player count or attempt limit')
    if ocean_coverage not in (60, 70, 80):
        raise ValueError('Ocean coverage must be 60, 70 or 80 percent')
    for attempt in range(max_attempts):
        # Preserve unchecked Int32 addition in the original generator.
        noise_seed = seed32(seed + 0x1234 * attempt)
        heights = HeightMap(noise_seed, width, height, _SCALE[landform])
        world = from_heights(heights, size, seed, ocean_coverage)
        accepted = acceptable(world, landform, ocean_coverage)
        if accepted or attempt == max_attempts - 1:
            return ShapeResult(continental_shelf(world), attempt + 1, accepted)
    raise AssertionError('Unreachable generation loop')
