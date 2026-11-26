from dataclasses import replace
import unittest

from openciv3.improvement_render import ROAD_DIRECTIONS, connection_mask, improvement_draws
from openciv3.map_view import MapCamera
from openciv3.terrain_features import tile_id, tile_random
from openciv3.world import Overlay
import test_borders


class ImprovementRenderTests(unittest.TestCase):
    def fixture(self):
        world = test_borders.world_map()
        camera = MapCamera(world.width, world.height, False, False, 800, 600)
        camera.center_on(10, 10)
        return world, camera

    def center_draws(self, world, camera, snapshots, cities=None, seed=0):
        x, y = camera.screen_position(10, 10)
        return [draw for draw in improvement_draws(world, camera, seed, snapshots, cities or set())
                if (draw.x, draw.y) == (x - 64, y - 32)]

    def test_all_road_connection_masks(self):
        world, _ = self.fixture()
        for mask in range(256):
            network = {(10 + dx, 10 + dy) for i, (dx, dy) in enumerate(ROAD_DIRECTIONS) if mask & (1 << i)}
            self.assertEqual(connection_mask(world, (10, 10), network), mask)

    def test_irrigation_road_mine_order_and_irrigation_layout(self):
        world, camera = self.fixture()
        flags = Overlay.IRRIGATION | Overlay.ROAD | Overlay.MINE
        snapshots = {(10, 10): flags, (9, 9): Overlay.IRRIGATION, (11, 11): Overlay.IRRIGATION,
                     (12, 10): Overlay.ROAD}
        draws = self.center_draws(world, camera, snapshots)
        self.assertEqual([d.texture for d in draws], ['terrain_improvements.irrigation.grass',
                                                    'terrain_improvements.road', 'terrain_improvements.mine'])
        self.assertEqual(draws[0].source, (128, 128, 128, 64))  # NW + SE = 9
        self.assertEqual(draws[1].source, (256, 0, 128, 64))  # East = 2

    def test_rail_replaces_road_but_keeps_road_only_branches(self):
        world, camera = self.fixture()
        snapshots = {(10, 10): Overlay.ROAD | Overlay.RAILROAD, (11, 9): Overlay.ROAD,
                     (12, 10): Overlay.ROAD | Overlay.RAILROAD}
        draws = self.center_draws(world, camera, snapshots)
        self.assertEqual([(d.texture, d.source) for d in draws], [
            ('terrain_improvements.road', (128, 0, 128, 64)),
            ('terrain_improvements.railroad', (256, 0, 128, 64))])

    def test_full_rail_junction_uses_extra_variation_row(self):
        world, camera = self.fixture()
        snapshots = {(10 + dx, 10 + dy): Overlay.RAILROAD for dx, dy in ROAD_DIRECTIONS}
        snapshots[10, 10] = Overlay.RAILROAD
        for seed in range(30):
            draw = self.center_draws(world, camera, snapshots, seed=seed)[0]
            variant = tile_random(tile_id(world, world.tile_at(10, 10)), seed, 17, 0x31C)
            self.assertEqual(draw.source, ((variant - 1) * 128, 16 * 64, 128, 64) if variant
                             else (15 * 128, 15 * 64, 128, 64))

    def test_last_seen_overlays_do_not_leak_current_improvements(self):
        world, camera = self.fixture()
        world = replace(world, tiles=tuple(replace(t, overlays=Overlay.RAILROAD | Overlay.MINE) for t in world.tiles))
        self.assertEqual(improvement_draws(world, camera, 0, {}, set()), [])
        draws = self.center_draws(world, camera, {(10, 10): Overlay.ROAD})
        self.assertEqual([(d.texture, d.source) for d in draws], [('terrain_improvements.road', (0, 0, 128, 64))])

    def test_city_rail_connections_require_a_last_seen_railroad(self):
        world, camera = self.fixture()
        cities = {(12, 10), (14, 10)}
        snapshots = {(10, 10): Overlay.RAILROAD, (12, 10): Overlay(0), (14, 10): Overlay(0)}
        self.assertEqual(self.center_draws(world, camera, snapshots, cities)[0].source, (0, 0, 128, 64))
        snapshots[12, 10] = Overlay.RAILROAD
        self.assertEqual(self.center_draws(world, camera, snapshots, cities)[0].source, (256, 0, 128, 64))
        # No road seed means disconnected adjacent cities remain disconnected.
        self.assertEqual(improvement_draws(world, camera, 0, {(12, 10): Overlay(0), (14, 10): Overlay(0)}, cities), [])

    def test_damage_masks_use_distinct_diagonal_order_and_atlas_rows(self):
        from openciv3.improvement_render import DAMAGE_DIRECTIONS
        world, camera = self.fixture()
        for flag, name, salt in ((Overlay.CRATERS, 'craters', 0x24A5), (Overlay.POLLUTION, 'pollution', 0x11C8)):
            for mask in range(16):
                snapshots = {(10, 10): flag}
                snapshots.update({(10 + dx, 10 + dy): flag for bit, (dx, dy) in enumerate(DAMAGE_DIRECTIONS)
                                  if mask & (1 << bit)})
                draw = self.center_draws(world, camera, snapshots)[0]
                index = mask + 9 if mask else tile_random(tile_id(world, world.tile_at(10, 10)), 0, 10, salt)
                self.assertEqual(draw.texture, 'terrain_improvements.' + name)
                self.assertEqual(draw.source, (index % 5 * 128, index // 5 * 64, 128, 64))

    def test_fortification_upgrade_and_damage_draw_order(self):
        world, camera = self.fixture()
        flags = Overlay.MINE | Overlay.CRATERS | Overlay.FORTRESS | Overlay.BARRICADE | Overlay.BARBARIAN_CAMP | Overlay.POLLUTION
        draws = self.center_draws(world, camera, {(10, 10): flags})
        self.assertEqual([draw.texture for draw in draws], ['terrain_improvements.mine', 'terrain_improvements.craters',
            'terrain_improvements.barricade', 'terrain.barbarian_camp', 'terrain_improvements.pollution'])
        draws = self.center_draws(world, camera, {(10, 10): Overlay.FORTRESS})
        self.assertEqual(draws[0].texture, 'terrain_improvements.fortress')

    def test_configured_improvement_order_uses_stable_layers(self):
        world, camera = self.fixture()
        snapshots = {(10, 10): Overlay.MINE | Overlay.CRATERS | Overlay.POLLUTION}
        draws = improvement_draws(world, camera, 0, snapshots, set(),
                                  draw_order=(('craters', 12),))
        self.assertEqual([draw.texture for draw in draws], [
            'terrain_improvements.mine', 'terrain_improvements.pollution', 'terrain_improvements.craters',
        ])

    def test_ruins_are_centered_at_native_size_and_use_snapshot(self):
        world, camera = self.fixture()
        world = replace(world, tiles=tuple(replace(tile, ruin=1) for tile in world.tiles))
        self.assertEqual(improvement_draws(world, camera, 0, {}, set()), [])
        draws = improvement_draws(world, camera, 0, {}, set(), ruins=frozenset({(10, 10)}))
        self.assertEqual(len(draws), 1)
        x, y = camera.screen_position(10, 10)
        self.assertEqual((draws[0].x, draws[0].y, draws[0].source[2:]), (x - 83.5, y - 47.5, (167, 95)))

    def test_ruin_snapshot_changes_only_when_observed(self):
        from openciv3.visibility import TileKnowledge
        world, _ = self.fixture()
        world = replace(world, tiles=tuple(replace(tile, ruin=1) if (tile.x, tile.y) == (10, 10) else tile for tile in world.tiles))
        knowledge = TileKnowledge()
        knowledge.observe(world, {(10, 10)})
        self.assertIn((10, 10), knowledge.known_ruins)
        cleared = replace(world, tiles=tuple(replace(tile, ruin=0) for tile in world.tiles))
        knowledge.observe(cleared, set())
        self.assertIn((10, 10), knowledge.known_ruins)
        knowledge.observe(cleared, {(10, 10)})
        self.assertNotIn((10, 10), knowledge.known_ruins)
