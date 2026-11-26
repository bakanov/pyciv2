from dataclasses import replace
import unittest

from openciv3.map_view import MapCamera
from openciv3.resource_render import resource_draws
from openciv3.rules import Resource, ResourceKind, Yield
import test_borders


class ResourceRenderTests(unittest.TestCase):
    def fixture(self):
        base = test_borders.world_map()
        world = replace(base, tiles=tuple(replace(tile, resource=0 if (tile.x, tile.y) == (10, 10) else -1)
                                         for tile in base.tiles))
        resource = Resource("Iron", "GOOD_Iron", ResourceKind.STRATEGIC, 0, 0, 17, 2, Yield(0, 1, 0))
        camera = MapCamera(world.width, world.height, False, False, 800, 600)
        camera.center_on(10, 10)
        return world, camera, resource

    def test_research_and_exploration_both_gate_icons(self):
        world, camera, resource = self.fixture()
        for technologies, known, count in ((set(), {(10, 10)}, 0), ({2}, set(), 0), ({2}, {(10, 10)}, 1)):
            draws = resource_draws(world, camera, (resource,), technologies, known)
            self.assertEqual(len(draws), count)
        self.assertEqual(len(resource_draws(world, camera, (replace(resource, prerequisite=-1),), set(), None)), 1)

    def test_icon_id_is_distinct_from_resource_id_and_scales_around_center(self):
        world, camera, resource = self.fixture()
        camera.set_zoom(2, 400, 300)
        draw = resource_draws(world, camera, (resource,), {2}, None)[0]
        x, y = camera.screen_position(10, 10)
        self.assertEqual((draw.icon, draw.x, draw.y), (17, x - 50, y - 50))

    def test_debug_reveal_does_not_reveal_unexplored_tiles(self):
        world, camera, resource = self.fixture()
        self.assertEqual(len(resource_draws(world, camera, (resource,), set(), None, show_undiscovered=True)), 1)
        self.assertEqual(resource_draws(world, camera, (resource,), set(), set(), show_undiscovered=True), [])

    def test_invalid_resource_reference_is_reported(self):
        world, camera, _ = self.fixture()
        with self.assertRaisesRegex(ValueError, "invalid resource"):
            resource_draws(world, camera, (), set(), None)
