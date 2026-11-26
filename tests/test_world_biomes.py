from dataclasses import replace
import hashlib
import json
from pathlib import Path
import struct
import unittest

from strategy.random import MapRandom
from openciv3.world_biomes import Temperature, add_biomes, assign_biomes, split_regions
from openciv3.world_vegetation import Climate
from test_world_elevation import reference_world


def biome_world(seed):
    world = reference_world(seed)
    tiles = []
    for tile in world.tiles:
        x, y = tile.x, tile.y
        overlay = 13 if tile.base_terrain == 13 else 5 if (x+5*y)%11 == 0 else 6 if (x+7*y)%13 == 0 else 10 if (x+9*y)%23 == 0 else 2
        tiles.append(replace(tile, overlay_terrain=overlay))
    return replace(world, tiles=tuple(tiles))


class WorldBiomeTests(unittest.TestCase):
    def test_regions_and_terrain_match_original_methods(self):
        reference = json.loads((Path(__file__).parent/'fixtures/legacy_biomes.json').read_text())
        worlds = {seed: biome_world(seed) for seed in (0, 2147483647)}
        regions = {seed: split_regions(world) for seed, world in worlds.items()}
        for row in reference:
            with self.subTest(seed=row['seed'], temperature=row['temperature'], climate=row['climate']):
                world = worlds[row['seed']]
                ids = regions[row['seed']]
                self.assertEqual(hashlib.sha256(struct.pack('<'+'i'*len(ids), *ids)).hexdigest(), row['regions_sha'])
                result = assign_biomes(world, ids, Temperature(row['temperature']), Climate(row['climate']))
                self.assertEqual(hashlib.sha256(bytes(value for t in result.tiles for value in
                                                       (t.base_terrain, t.overlay_terrain))).hexdigest(), row['sha'])
                for before, after, region in zip(world.tiles, result.tiles, ids):
                    if region == -1:
                        self.assertEqual(before, after)
                    if after.base_terrain == 3:
                        self.assertTrue(all(n.base_terrain in (2, 3, 11, 12, 13) or n.overlay_terrain in (5, 6, 10)
                                            for n in result.neighbors(after)))

    def test_all_water_and_isolated_land(self):
        original = reference_world(0)
        sea = replace(original, tiles=tuple(replace(t, base_terrain=13, overlay_terrain=13) for t in original.tiles))
        self.assertEqual(split_regions(sea), (-1,)*len(sea.tiles))
        self.assertEqual(add_biomes(sea, Temperature.COOL, Climate.NORMAL), sea)
        tiles = list(sea.tiles)
        tiles[100] = replace(tiles[100], base_terrain=2, overlay_terrain=2)
        island = replace(sea, tiles=tuple(tiles))
        regions = split_regions(island)
        self.assertEqual(regions.count(0), 1)
        self.assertEqual(regions[100], 0)
        self.assertEqual(regions.count(-1), len(regions)-1)

    def test_invalid_regions_and_settings(self):
        world = biome_world(0)
        regions = split_regions(world)
        for ids in ((), (-1,)*len(world.tiles), (0,)*len(world.tiles)):
            with self.assertRaises(ValueError):
                assign_biomes(world, ids, Temperature.COOL, Climate.NORMAL)
        with self.assertRaises(ValueError):
            assign_biomes(world, regions, 'unknown', Climate.NORMAL)
        with self.assertRaises(ValueError):
            assign_biomes(world, regions, Temperature.COOL, 'unknown')

    def test_shuffle_empty_and_singleton_do_not_consume_random(self):
        random, control = MapRandom(42), MapRandom(42)
        for values in ([], [7]):
            original = list(values)
            random.shuffle(values)
            self.assertEqual(values, original)
        self.assertEqual(random.next(), control.next())
