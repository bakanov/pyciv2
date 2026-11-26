from collections import Counter
import hashlib
import json
from pathlib import Path
import unittest

from strategy.random import MapRandom, seed32
from openciv3.world import Overlay, Tile, WorldMap
from openciv3.world_elevation import HILLS, MOUNTAINS, VOLCANO, WorldAge, add_elevation


def reference_world(seed):
    tiles = []
    for y in range(60):
        for x in range(y % 2,80,2):
            terrain = 13 if (x+3*y) % 7 == 0 else 2
            tiles.append(Tile(x,y,-1,-1,-1,terrain,terrain,0,0,Overlay(0),0,0,-1,-1,-1,False,0,-1))
    return WorldMap(80,60,True,False,False,seed,4,4,(),tuple(tiles),(),(),())


class WorldElevationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reference = json.loads((Path(__file__).parent/'fixtures/legacy_elevation.json').read_text())

    def test_map_random_matches_legacy_raw_bounded_float_and_wide_ranges(self):
        for row in self.reference['randoms']:
            with self.subTest(seed=row['seed']):
                random = MapRandom(row['seed'])
                self.assertEqual([random.next() for _ in range(30)],row['raw'])
                self.assertEqual([random.next(100) for _ in range(30)],row['bounded'])
                self.assertEqual([random.next_double() for _ in range(30)],row['doubles'])
                self.assertEqual([random.next_range(-2147483648,2147483647) for _ in range(30)],row['large'])

    def test_random_degenerate_ranges_consume_samples_and_invalid_bounds_do_not(self):
        first,second = MapRandom(15),MapRandom(15)
        self.assertEqual(first.next(0),0)
        second.next()
        self.assertEqual(first.next_range(7,7),7)
        second.next()
        with self.assertRaises(ValueError): first.next(-1)
        with self.assertRaises(ValueError): first.next_range(2,1)
        self.assertEqual(first.next(),second.next())
        self.assertEqual(seed32(2147483647+1),-2147483648)

    def test_elevation_fields_match_original_method_for_all_ages(self):
        counts_by_age = {}
        for row in self.reference['elevations']:
            with self.subTest(seed=row['seed'],age=row['age']):
                original = reference_world(row['seed'])
                world = add_elevation(original,WorldAge(row['age']))
                digest = hashlib.sha256(bytes(tile.overlay_terrain for tile in world.tiles)).hexdigest()
                self.assertEqual(digest,row['sha'])
                self.assertEqual(dict(Counter(str(t.overlay_terrain) for t in world.tiles)),row['counts'])
                for before,after in zip(original.tiles,world.tiles):
                    self.assertEqual(before.base_terrain,after.base_terrain)
                    if before.base_terrain == 13:
                        self.assertEqual(before,after)
                    if after.overlay_terrain == VOLCANO:
                        self.assertFalse(any(n.overlay_terrain == VOLCANO for n in world.neighbors(after)))
                self.assertTrue(all(t.base_terrain == t.overlay_terrain for t in original.tiles))
                counts_by_age[row['seed'],row['age']] = sum(t.overlay_terrain in (HILLS,MOUNTAINS,VOLCANO) for t in world.tiles)
        for seed in (0,2147483647):
            self.assertGreater(counts_by_age[seed,3],counts_by_age[seed,4])
            self.assertGreater(counts_by_age[seed,4],counts_by_age[seed,5])

    def test_unknown_age_fails_before_generation(self):
        with self.assertRaises(ValueError): add_elevation(reference_world(0),99)
