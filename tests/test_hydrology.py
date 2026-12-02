from dataclasses import replace
import unittest

from openciv3.hydrology import Hydrology, land_strip, river_edges
import test_borders


class HydrologyTests(unittest.TestCase):
    def test_twenty_tile_lakes_are_fresh_twenty_one_are_salt(self) -> None:
        for count in (20, 21):
            base = test_borders.world_map()
            world = replace(base, tiles=tuple(replace(tile, base_terrain=11) if i < count else tile for i, tile in enumerate(base.tiles)))
            hydro = Hydrology.from_world(world)
            self.assertEqual(len(hydro.freshwater), count if count == 20 else 0)
            shore = world.tile_at(0, 2)
            self.assertEqual(hydro.coastal(world, shore), count == 21)

    def test_land_strip_prevents_water_corner_connection(self) -> None:
        base = test_borders.world_map()
        world = replace(base, tiles=tuple(replace(tile, base_terrain=11) if (tile.x, tile.y) in ((8, 10), (10, 10)) else tile for tile in base.tiles))
        self.assertTrue(land_strip(world, world.tile_at(8, 10), world.tile_at(10, 10)))
        world = replace(world, tiles=tuple(replace(tile, base_terrain=11) if (tile.x, tile.y) == (9, 9) else tile for tile in world.tiles))
        self.assertFalse(land_strip(world, world.tile_at(8, 10), world.tile_at(10, 10)))

    def test_corner_crossing_requires_edges_on_both_sides(self) -> None:
        base = replace(test_borders.world_map(), biq_river_crossings=False)
        for flags, expected in ((1 << 5, False), ((1 << 5) | (1 << 3), True)):
            world = replace(base, tiles=tuple(replace(tile, river_connections=flags) if (tile.x, tile.y) == (10, 8) else tile for tile in base.tiles))
            center = world.tile_at(10, 10)
            self.assertEqual(bool(river_edges(world, center) & 1), expected)
            self.assertEqual(Hydrology(frozenset()).fresh_access(world, center), expected)
        # Cardinal connection bits alone are not diagonal river borders.
        tile = replace(base.tile_at(10, 10), river_connections=1)
        self.assertEqual(river_edges(base, tile), 0)

    def test_biq_crossings_follow_tile_flags(self) -> None:
        base = test_borders.world_map()
        world = replace(base, biq_river_crossings=True)
        tile = replace(world.tile_at(10, 10), river_connections=(1 << 7) | (1 << 1))
        self.assertEqual(river_edges(world, tile), (1 << 7) | (1 << 1))
        for bonus_bit, direction_bit in ((8, 0), (10, 2), (11, 4), (9, 6)):
            with self.subTest(bonus_bit=bonus_bit):
                tile = replace(tile, bonuses=1 << bonus_bit)
                self.assertEqual(river_edges(world, tile), (1 << 7) | (1 << 1) | (1 << direction_bit))
