from dataclasses import replace
import unittest

from openciv3.map_view import MapCamera
from openciv3.terrain_features import feature_draws, feature_sprite, hill_connection, tile_id, tile_random
import test_borders


class TerrainFeaturesTests(unittest.TestCase):
    def world(self, terrain=7, base_terrain=2, bonuses=0, surrounding=2):
        world = test_borders.world_map()
        return replace(world, tiles=tuple(replace(tile, base_terrain=base_terrain,
            overlay_terrain=terrain if (tile.x, tile.y) == (10, 10) else surrounding,
            bonuses=bonuses if (tile.x, tile.y) == (10, 10) else 0) for tile in world.tiles))

    def test_hash_matches_legacy_reference_values(self):
        for seed, identifier, a, b, c in ((0, 0, 0, 1, 378), (0, 1, 8, 0, 600),
                (1, 0, 8, 0, 600), (12345, 100, 0, 2, 167), (-1, 1, 3, 2, 42)):
            self.assertEqual(tile_random(identifier, seed, 10), a)
            self.assertEqual(tile_random(identifier, seed, 3, 7), b)
            self.assertEqual(tile_random(identifier, seed, 1000, -1), c)
        for seed, a, b, default, low in ((0, 0, 1, False, False), (0, 1, 2, True, False),
                (12345, 5, 100, True, True), (-1, 5, 100, True, False), (1, 0, 65535, True, True)):
            self.assertEqual(hill_connection(a, b, seed), default)
            self.assertEqual(hill_connection(a, b, seed, 0.3), low)
            self.assertEqual(hill_connection(b, a, seed), default)

    def test_tile_ids_follow_biq_row_order(self):
        world = self.world()
        self.assertEqual([tile_id(world, tile) for tile in world.tiles], list(range(1, len(world.tiles) + 1)))

    def test_forest_ground_pine_and_neighbor_size_variants(self):
        for base, suffix in ((2, ''), (1, 'plains.'), (0, 'tundra.')):
            for surrounding, size in ((2, 'large'), (5, 'small')):
                world = self.world(base_terrain=base, surrounding=surrounding)
                sprite = feature_sprite(world, world.tile_at(10, 10), 0)
                self.assertEqual(sprite.texture, 'terrain.forest.' + suffix + size)
                self.assertEqual((sprite.height, sprite.offset_y), (88, -56))
                self.assertLess(sprite.column, 4 if size == 'large' else 5)
            world = self.world(base_terrain=base, bonuses=1 << 5)
            self.assertEqual(feature_sprite(world, world.tile_at(10, 10), 0).texture,
                             'terrain.pine.' + ('forest' if base == 2 else 'plains' if base == 1 else 'tundra'))

    def test_jungle_and_mixed_marsh_atlas_ranges(self):
        for terrain in (8, 9):
            for surrounding in (2, 5):
                world = self.world(terrain=terrain, surrounding=surrounding)
                for seed in range(100):
                    sprite = feature_sprite(world, world.tile_at(10, 10), seed)
                    self.assertIn(sprite.row, (0, 1))
                    columns = 4 if sprite.texture.endswith('large') else 5 if terrain == 9 else 6
                    self.assertLess(sprite.column, columns)
                    self.assertEqual(sprite.offset_y, -44 if terrain == 9 else -56)

    def test_relief_vegetation_snow_and_connections(self):
        for terrain, kind in ((5, 'hill'), (6, 'mountain'), (10, 'volcano')):
            for surrounding, vegetation in ((2, 'base'), (7, 'forest'), (8, 'jungle')):
                world = self.world(terrain=terrain, surrounding=surrounding)
                sprite = feature_sprite(world, world.tile_at(10, 10), 0)
                self.assertEqual(sprite.texture, f'terrain.{kind}.{vegetation}')
                self.assertEqual((sprite.column, sprite.row), (0, 0))
            world = self.world(terrain=terrain, surrounding=5)
            sprite = feature_sprite(world, world.tile_at(10, 10), 0)
            self.assertNotEqual((sprite.column, sprite.row), (0, 0))
        world = self.world(terrain=6, surrounding=8, bonuses=1 << 4)
        self.assertEqual(feature_sprite(world, world.tile_at(10, 10), 0).texture, 'terrain.mountain.snow')

    def test_exploration_filter_and_scaled_position(self):
        world = self.world()
        camera = MapCamera(world.width, world.height, False, False, 800, 600)
        camera.center_on(10, 10)
        self.assertEqual(feature_draws(world, camera, 0, set()), [])
        draws = feature_draws(world, camera, 0, {(10, 10)})
        self.assertEqual(len(draws), 1)
        x, y = camera.screen_position(10, 10)
        self.assertEqual((draws[0].x, draws[0].y), (x - 64, y - 56))
