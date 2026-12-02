from dataclasses import replace
import unittest

from openciv3.map_view import MapCamera
from openciv3.terrain_features import feature_draws, feature_sprite, tile_id, tile_random
import test_borders


class TerrainFeaturesTests(unittest.TestCase):
    def world(self, terrain=7, base_terrain=2, bonuses=0, surrounding=2, center=(10, 10), shore=False):
        world = test_borders.world_map()
        shore_point = (center[0] + 1, center[1] - 1)
        return replace(world, tiles=tuple(replace(
            tile, base_terrain=11 if shore and (tile.x, tile.y) == shore_point else base_terrain,
            overlay_terrain=terrain if (tile.x, tile.y) == center else surrounding,
            bonuses=bonuses if (tile.x, tile.y) == center else 0) for tile in world.tiles))

    def test_hash_matches_legacy_reference_values(self):
        for seed, identifier, a, b, c in ((0, 0, 0, 1, 378), (0, 1, 8, 0, 600),
                (1, 0, 8, 0, 600), (12345, 100, 0, 2, 167), (-1, 1, 3, 2, 42)):
            self.assertEqual(tile_random(identifier, seed, 10), a)
            self.assertEqual(tile_random(identifier, seed, 3, 7), b)
            self.assertEqual(tile_random(identifier, seed, 1000, -1), c)

    def test_tile_ids_follow_biq_row_order(self):
        world = self.world()
        self.assertEqual([tile_id(world, tile) for tile in world.tiles], list(range(1, len(world.tiles) + 1)))

    def test_forest_ground_pine_and_neighbor_size_variants(self):
        for base, suffix, pine in ((2, '', 'forest'), (1, 'plains.', 'plains'), (0, 'tundra.', 'tundra')):
            for shore, size, columns in ((False, 'large', 4), (True, 'small', 5)):
                world = self.world(base_terrain=base, surrounding=5, shore=shore, center=(11, 11))
                sprite = feature_sprite(world, world.tile_at(11, 11))
                self.assertEqual(sprite.texture, 'terrain.forest.' + suffix + size)
                self.assertEqual((sprite.height, sprite.offset_y), (88, -56))
                self.assertEqual((sprite.column, sprite.row), (11 % columns, 1))
            world = self.world(base_terrain=base, bonuses=1 << 5, shore=True, center=(11, 11))
            sprite = feature_sprite(world, world.tile_at(11, 11))
            self.assertEqual(sprite.texture, 'terrain.pine.' + pine)
            self.assertEqual((sprite.column, sprite.row), (5, 1))

    def test_jungle_and_marsh_use_inland_and_shoreline_atlases(self):
        for terrain, name, shore_columns, offset in ((8, 'jungle', 6, -56), (9, 'marsh', 5, -32)):
            for shore, size, columns in ((False, 'large', 4), (True, 'small', shore_columns)):
                world = self.world(terrain=terrain, shore=shore, center=(11, 11))
                sprite = feature_sprite(world, world.tile_at(11, 11))
                self.assertEqual(sprite.texture, f'terrain.{name}.{size}')
                self.assertEqual((sprite.column, sprite.row, sprite.offset_y), (11 % columns, 1, offset))

    def test_relief_vegetation_snow_and_connections(self):
        for terrain, kind in ((5, 'hill'), (6, 'mountain'), (10, 'volcano')):
            for surrounding, vegetation in ((2, 'base'), (7, 'forest'), (8, 'jungle')):
                world = self.world(terrain=terrain, surrounding=surrounding)
                sprite = feature_sprite(world, world.tile_at(10, 10))
                self.assertEqual(sprite.texture, f'terrain.{kind}.{vegetation}')
                self.assertEqual((sprite.column, sprite.row), (0, 0))
            world = self.world(terrain=terrain, surrounding=5)
            sprite = feature_sprite(world, world.tile_at(10, 10))
            self.assertEqual((sprite.column, sprite.row), (3, 3))
        world = self.world(terrain=6, surrounding=8, bonuses=1 << 4)
        self.assertEqual(feature_sprite(world, world.tile_at(10, 10)).texture, 'terrain.mountain.snow')

    def test_relief_uses_atlas_direction_bits_and_remembered_terrain(self):
        world = self.world(terrain=6, surrounding=5)
        tile = world.tile_at(10, 10)
        for point, expected_index in (((9, 9), 1), ((11, 9), 2), ((9, 11), 4), ((11, 11), 8)):
            sprite = feature_sprite(world, tile, {point: 5})
            self.assertEqual(sprite.column + sprite.row * 4, expected_index)
        for center, vegetation in (((10, 10), 'forest'), ((11, 11), 'jungle')):
            world = self.world(terrain=6, center=center)
            x, y = center
            remembered = {(x - 1, y - 1): 7, (x + 1, y - 1): 7, (x - 1, y + 1): 8, (x + 1, y + 1): 8}
            sprite = feature_sprite(world, world.tile_at(*center), remembered)
            self.assertEqual(sprite.texture, f'terrain.mountain.{vegetation}')

    def test_bonus_grassland_uses_original_overlay(self):
        world = self.world(terrain=2, bonuses=1, center=(11, 11))
        sprite = feature_sprite(world, world.tile_at(11, 11))
        self.assertEqual((sprite.texture, sprite.column, sprite.row), ('terrain.tnt', 0, 3))

    def test_exploration_filter_and_scaled_position(self):
        world = self.world()
        camera = MapCamera(world.width, world.height, False, False, 800, 600)
        camera.center_on(10, 10)
        self.assertEqual(feature_draws(world, camera, set()), [])
        draws = feature_draws(world, camera, {(10, 10)})
        self.assertEqual(len(draws), 1)
        x, y = camera.screen_position(10, 10)
        self.assertEqual((draws[0].x, draws[0].y), (x - 64, y - 56))
