from contextlib import chdir
from dataclasses import replace
from itertools import product
from pathlib import Path
import unittest

from civ3_console import native_api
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

    def test_inspector_draw_plan_brightens_explored_fog_and_masks_only_covered_sprites(self):
        with chdir(Path(__file__).resolve().parents[1] / "C7"):
            session, _ = native_api.advance(native_api.create_session("Rome", "Chieftain"))
            session, _ = native_api.execute(session, "select 0")
            session, _ = native_api.execute(session, "found Rome")
            game = session.game
            world = game.world
            camera = MapCamera(world.width, world.height, world.wrap_x, world.wrap_y, 850, 580)
            camera.center_on(54, 52)
            known = game.visibility[game.human_player]
            explored = (58, 50)
            unknown = (60, 50)
            self.assertNotIn(explored, known.visible)
            known.reveal(world, {explored})
            self.assertNotIn(unknown, known.known)

            def frame(tile=None, anchor=None):
                inspection = (tile, anchor or camera.screen_position(*tile)) if tile is not None else None
                commands, names = native_api.render_data(
                    session, camera.x, camera.y, 1, 850, 580, 1, inspection=inspection,
                )
                rows = [commands[offset:offset + 16] for offset in range(0, len(commands), 16)]
                return [(draw, names[int(draw[9])] if draw[9] >= 0 else "") for draw in rows]

            def fog(frame_rows):
                return [draw[:9] for draw, name in frame_rows if draw[0] == 0 and "fog" in name.lower()]

            def sprites(frame_rows, opcode):
                return [name for draw, name in frame_rows if draw[0] == opcode]

            def city_art(frame_rows):
                return [name for draw, name in frame_rows if draw[0] == 0 and "/cities/" in name.lower()]

            baseline = frame()
            self.assertTrue(fog(baseline))
            self.assertTrue(city_art(baseline))
            visibility_before = known.visible.copy()
            known_before = known.known.copy()
            self.assertNotEqual(fog(frame(explored)), fog(baseline))
            self.assertEqual(fog(frame(unknown)), fog(baseline))
            self.assertEqual(known.known, known_before)
            self.assertEqual(known.visible, visibility_before)

            self.assertTrue(any(label.startswith("Rome") for label in sprites(baseline, 2)))
            self.assertTrue(sprites(baseline, 1))
            over_city = frame((54, 52))
            self.assertFalse(sprites(over_city, 2))
            self.assertFalse(sprites(over_city, 1))
            self.assertFalse(city_art(over_city))
            below_city = frame((54, 52), camera.screen_position(54, 54))
            self.assertFalse(sprites(below_city, 2))
            self.assertEqual(city_art(below_city), city_art(baseline))
            self.assertEqual(sprites(below_city, 1), sprites(baseline, 1))

    def test_map_edges_remain_unexplored(self):
        world = test_borders.world_map()
        camera = MapCamera(world.width, world.height, False, False, 800, 600)
        known = {(tile.x, tile.y) for tile in world.tiles}
        draws = fog_draws(world, camera, known, known)
        self.assertTrue(draws)
        self.assertTrue(all(draw.row != 8 or draw.column != 8 for draw in draws))
