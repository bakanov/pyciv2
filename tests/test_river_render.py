from dataclasses import replace
import unittest

from openciv3.map_view import MapCamera
from openciv3.river_render import river_draws, river_sprite
import test_borders


class RiverRenderTests(unittest.TestCase):
    def tile(self, connections=0, bonuses=0, terrain=2):
        return replace(test_borders.world_map().tiles[0], river_connections=connections,
                       bonuses=bonuses, base_terrain=terrain)

    def test_all_junction_indices_and_both_sides_of_each_edge(self):
        for index in range(1, 16):
            for reverse in (False, True):
                bits = [0, 0, 0, 0]
                edges = ((3, 1), (0, 3), (2, 7), (1, 5)) if reverse else ((0, 5), (1, 7), (3, 3), (2, 1))
                for i, (tile, bit) in enumerate(edges):
                    if index & (1 << i):
                        bits[tile] |= 1 << bit
                result = river_sprite(*(self.tile(flags) for flags in bits))
                key = "terrain.river" if index in (1, 2, 4, 8) else "terrain.river_delta"
                self.assertEqual(result, (key, index))

    def test_single_ended_water_junctions_use_delta_sheet(self):
        for water_tile in range(4):
            tiles = [self.tile(1 << 5), self.tile(), self.tile(), self.tile()]
            tiles[water_tile] = replace(tiles[water_tile], base_terrain=11)
            self.assertEqual(river_sprite(*tiles), ("terrain.river_delta", 1))

    def test_oasis_uses_cardinal_bonus_flags_and_missing_neighbors_are_safe(self):
        self.assertIsNone(river_sprite(None, None, None, None))
        self.assertIsNone(river_sprite(*(self.tile(0x55) for _ in range(4))))
        for tile, bit in enumerate((11, 9, 8, 10)):
            tiles = [None] * 4
            tiles[tile] = self.tile(bonuses=1 << bit)
            self.assertEqual(river_sprite(*tiles), ("terrain.river_delta", 0))

    def test_river_position_visibility_and_wrapped_neighbor(self):
        base = test_borders.world_map()
        world = replace(base, wrap_x=True, tiles=tuple(
            replace(tile, river_connections=1 << 5) if (tile.x, tile.y) == (0, 8)
            else replace(tile, river_connections=0, bonuses=0) for tile in base.tiles))
        camera = MapCamera(world.width, world.height, True, False, 800, 600)
        camera.center_on(19, 9)
        self.assertEqual(river_draws(world, camera, set()), [])
        draws = river_draws(world, camera, {(19, 9)})
        self.assertEqual(len(draws), 1)
        x, y = camera.screen_position(19, 9)
        self.assertEqual((draws[0].sprite, draws[0].x, draws[0].y), (1, x, y - 32))
