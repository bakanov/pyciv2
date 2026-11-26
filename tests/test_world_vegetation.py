from dataclasses import replace
import unittest
from unittest.mock import patch

from openciv3.world_vegetation import (
    Climate, FOREST, JUNGLE, MARSH, PINE, VegetationRules, add_vegetation,
)
from test_world_elevation import reference_world


class WorldVegetationTests(unittest.TestCase):
    def run_controlled(self, world, heights, *, rolls=(), doubles=(), climate=Climate.NORMAL,
                       rules=VegetationRules()):
        with patch('openciv3.world_vegetation.HeightMap') as height_type, \
             patch('openciv3.world_vegetation.MapRandom') as random_type:
            height_type.return_value.find_sea_level.side_effect = lambda percentile: percentile
            height_type.return_value.get_height.side_effect = heights
            random_type.return_value.next.side_effect = rolls
            random_type.return_value.next_double.side_effect = doubles
            result = add_vegetation(world, climate, rules)
            return result, random_type.return_value

    def test_forests_preserve_flags_and_random_consumption(self):
        original = reference_world(0)
        tiles = tuple(replace(original.tiles[i], base_terrain=base, overlay_terrain=base,
                              bonuses=1) for i, base in enumerate((0, 3, 1, 2, 2)))
        world = replace(original, tiles=tiles)
        result, random = self.run_controlled(world, [70]*5, rolls=[0, 0, 0, 0, 99], doubles=[.6, .61])
        self.assertEqual([t.overlay_terrain for t in result.tiles], [0, FOREST, FOREST, FOREST, 2])
        self.assertEqual([t.bonuses for t in result.tiles], [1, 1 | PINE, 1, 1 | PINE, 1])
        self.assertEqual(random.next.call_count, 5)
        self.assertEqual(random.next_double.call_count, 2)
        self.assertEqual(world.tiles, tiles)

    def test_jungle_latitude_marsh_and_excluded_terrain(self):
        original = reference_world(0)
        template = replace(original.tiles[0], base_terrain=2, overlay_terrain=2)
        tiles = (replace(template, y=30), replace(template, y=0),
                 replace(template, y=30, base_terrain=1), replace(template, y=30),
                 replace(template, base_terrain=13, overlay_terrain=13),
                 *(replace(template, overlay_terrain=h) for h in (5, 6, 10)))
        result, random = self.run_controlled(replace(original, tiles=tiles), [15, 15, 15, 55])
        self.assertEqual([t.overlay_terrain for t in result.tiles], [JUNGLE, 2, 2, MARSH, 13, 5, 6, 10])
        random.next.assert_not_called()
        self.assertEqual(result.tiles[4:], tiles[4:])

    def test_climate_bands_and_custom_permissions(self):
        original = reference_world(0)
        tile = replace(original.tiles[0], y=30, base_terrain=0, overlay_terrain=0)
        world = replace(original, tiles=(tile, tile, tile))
        rules = VegetationRules(frozenset((0,)), frozenset((0,)), frozenset((0,)))
        wet, _ = self.run_controlled(world, [62, 30, 59], rolls=[29], doubles=[0],
                                     climate=Climate.WET, rules=rules)
        arid, random = self.run_controlled(world, [62, 30, 59], climate=Climate.ARID, rules=rules)
        self.assertEqual([t.overlay_terrain for t in wet.tiles], [FOREST, JUNGLE, MARSH])
        self.assertEqual(arid, world)
        random.next.assert_not_called()

    def test_real_generation_is_repeatable_and_preserves_base_and_water(self):
        original = reference_world(2147483647)
        for climate in Climate:
            result = add_vegetation(original, climate)
            self.assertEqual(result, add_vegetation(original, climate))
            self.assertTrue(any(t.overlay_terrain == FOREST for t in result.tiles))
            self.assertTrue(any(t.overlay_terrain == JUNGLE for t in result.tiles))
            for before, after in zip(original.tiles, result.tiles):
                self.assertEqual(before.base_terrain, after.base_terrain)
                if before.base_terrain == 13:
                    self.assertEqual(before, after)
                if after.overlay_terrain == JUNGLE:
                    self.assertLess(abs(90 - after.y / (result.height - 1) * 180),
                                    {Climate.ARID: 20, Climate.NORMAL: 23, Climate.WET: 30}[climate])
        with self.assertRaises(ValueError):
            add_vegetation(original, 'unknown')
