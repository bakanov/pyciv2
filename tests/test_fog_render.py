from dataclasses import replace
from itertools import product
import unittest

from openciv3.fog_render import fog_draws, fog_sprite
from openciv3.map_view import MapCamera
import test_borders


class FogRenderTests(unittest.TestCase):
    def test_all_eighty_one_atlas_states_and_fully_visible_skip(self):
        cells = set()
        for n, w, e, s in product(range(3), repeat=4):
            sprite = fog_sprite(n, w, e, s)
            if sprite is None:
                self.assertEqual((n, w, e, s), (2, 2, 2, 2))
            else:
                self.assertEqual(sprite, (n + 3 * w, e + 3 * s))
                cells.add(sprite)
        self.assertEqual(len(cells), 80)
        with self.assertRaises(ValueError):
            fog_sprite(3, 0, 0, 0)

    def test_unexplored_target_is_not_revealed_and_explored_target_is_brightened(self):
        world = test_borders.world_map()
        camera = MapCamera(world.width, world.height, False, False, 800, 600)
        camera.center_on(10, 10)
        x, y = camera.screen_position(10, 10)
        def center(known, active, target=None):
            return next(draw for draw in fog_draws(world, camera, known, active, target=target)
                        if (draw.x, draw.y) == (x - 64, y - 64))
        self.assertEqual((center(set(), {(10, 10)}, (10, 10)).column,
                          center(set(), {(10, 10)}, (10, 10)).row), (0, 0))
        explored = center({(10, 10)}, set())
        self.assertEqual((explored.column, explored.row), (0, 3))
        target = center({(10, 10)}, set(), (10, 10))
        self.assertEqual((target.column, target.row), (0, 6))

    def test_wrapped_visible_world_has_no_fog_and_explored_world_is_dimmed(self):
        world = replace(test_borders.world_map(), wrap_x=True, wrap_y=True)
        camera = MapCamera(world.width, world.height, True, True, 3000, 1500)
        known = {(tile.x, tile.y) for tile in world.tiles}
        self.assertEqual(fog_draws(world, camera, known, known), [])
        draws = fog_draws(world, camera, known, set())
        self.assertTrue(draws)
        self.assertEqual({(draw.column, draw.row) for draw in draws}, {(4, 4)})
        explored = known - {(0, 0)}
        self.assertTrue(fog_draws(world, camera, known, explored))
        self.assertEqual(fog_draws(world, camera, known, explored, target=(world.width, world.height)), [])

    def test_map_edges_remain_unexplored(self):
        world = test_borders.world_map()
        camera = MapCamera(world.width, world.height, False, False, 800, 600)
        known = {(tile.x, tile.y) for tile in world.tiles}
        draws = fog_draws(world, camera, known, known)
        self.assertTrue(draws)
        self.assertTrue(all(draw.row != 8 or draw.column != 8 for draw in draws))
