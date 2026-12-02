from dataclasses import replace
import unittest

from openciv3.map_view import MapCamera, terrain_draws, tile_coordinates
import test_borders


class MapViewTests(unittest.TestCase):
    def test_pick_centers_and_each_side_of_diamond(self):
        camera = MapCamera(20, 20, True, True, 800, 600)
        camera.set_location(-123.5, 790.25)
        camera.set_zoom(0.7, 400, 300)
        for y in range(-6, 7):
            for x in range(-6 + y % 2, 7, 2):
                cx, cy = camera.screen_position(x, y)
                for dx, dy in ((0, 0), (60, 0), (-60, 0), (0, 30), (0, -30)):
                    self.assertEqual(camera.pick(cx + dx * camera.zoom, cy + dy * camera.zoom), (x, y))
        self.assertEqual(tile_coordinates(0.1, 0.1), (-1, -1))
        self.assertEqual(tile_coordinates(0.9, 0.9), (0, 0))

    def test_zoom_keeps_anchor_and_limits_scale(self):
        camera = MapCamera(20, 20, True, True, 800, 600)
        camera.set_location(150, 91)
        before = ((camera.x + 200) / camera.zoom, (camera.y + 100) / camera.zoom)
        camera.set_zoom(2.5, 200, 100)
        self.assertEqual(((camera.x + 200) / camera.zoom, (camera.y + 100) / camera.zoom), before)
        camera.set_zoom(100, 0, 0)
        self.assertEqual(camera.zoom, 4)
        camera.set_zoom(0, 0, 0)
        self.assertEqual(camera.zoom, 0.1)

    def test_camera_bounds_include_ui_margins_and_small_maps(self):
        camera = MapCamera(20, 20, False, False, 800, 600)
        camera.set_location(-999, -999)
        self.assertEqual((camera.x, camera.y), (0, -70))
        camera.set_location(9999, 9999)
        self.assertEqual((camera.x, camera.y), (544, 212))
        camera.set_zoom(0.1, 0, 0)
        camera.set_location(-9999, -9999)
        self.assertAlmostEqual(camera.x, -665.6)
        self.assertAlmostEqual(camera.y, -532.8)

    def test_automatic_focus_keeps_nearby_tiles_including_wrapped_copies(self):
        camera = MapCamera(20, 20, True, True, 800, 600)
        camera.center_on(0, 0)
        before = camera.x, camera.y
        self.assertFalse(camera.center_if_outside_focus(2, 0))
        self.assertFalse(camera.center_if_outside_focus(19, 19))
        self.assertEqual((camera.x, camera.y), before)
        self.assertTrue(camera.center_if_outside_focus(10, 10))
        self.assertEqual(camera.screen_position(10, 10), (400, 300))

    def test_visible_tiles_keep_wrapped_copies(self):
        world = replace(test_borders.world_map(), wrap_x=True, wrap_y=True)
        camera = MapCamera(world.width, world.height, True, True, 3000, 1500)
        visible = camera.visible_tiles(world)
        self.assertGreater(len(visible), len({(tile.x, tile.y) for tile, _, _ in visible}))
        self.assertTrue(all((x - y) % 2 == 0 for _, x, y in visible))

    def test_terrain_coverage_and_exploration_filter(self):
        world = test_borders.world_map()
        camera = MapCamera(world.width, world.height, False, False, 800, 600)
        camera.center_on(10, 10)
        self.assertEqual(terrain_draws(world, camera, set()), [])
        draws = terrain_draws(world, camera, {(10, 10)})
        self.assertEqual(len(draws), 4)
        x, y = camera.screen_position(10, 10)
        self.assertEqual({(d.x, d.y) for d in draws},
                         {(x - 64, y - 64), (x - 64, y), (x - 128, y - 32), (x, y - 32)})
        all_draws = terrain_draws(world, camera)
        self.assertEqual(len(all_draws), len({(d.x, d.y) for d in all_draws}))
