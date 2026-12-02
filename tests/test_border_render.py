from dataclasses import replace
import unittest

from openciv3.border_render import border_draws, player_colors, recolor_border
from openciv3.map_view import MapCamera
import test_borders
import test_players


class BorderRenderTests(unittest.TestCase):
    def test_recolor_changes_only_template_colors_and_preserves_alpha(self):
        rgba = bytes((236, 255, 0, 128, 255, 0, 0, 0, 5, 6, 7, 255))
        self.assertEqual(recolor_border(rgba, (100, 200, 50)), bytes((100, 200, 50, 128, 80, 160, 40, 0, 5, 6, 7, 255)))
        with self.assertRaises(ValueError):
            recolor_border(b'abc', (1, 2, 3))

    def test_color_second_pass_resolves_primary_secondary_collision(self):
        from openciv3.players import initialize_players
        players = initialize_players(test_players.PlayerInitializationTests().definition())
        players[0].included = False
        players[1].primary_color, players[1].secondary_color = 2, 18
        players[2].primary_color, players[2].secondary_color = 2, 2
        self.assertEqual(player_colors(players), {1: 18, 2: 2})

    def test_adjacent_cities_of_same_civilization_have_no_internal_border(self):
        world = test_borders.world_map()
        camera = MapCamera(world.width, world.height, False, False, 800, 600)
        camera.center_on(10, 10)
        cities = [test_borders.city(0, 10, 10), test_borders.city(1, 11, 9)]
        cities[1].owner = cities[0].owner
        ownership = {(10, 10): 0, (11, 9): 1}
        draws = border_draws(world, camera, cities, ownership, set(ownership))
        self.assertEqual(len(draws), 6)
        cities[1].owner = cities[0].owner + 1
        self.assertEqual(len(border_draws(world, camera, cities, ownership, set(ownership))), 8)
        self.assertEqual(border_draws(world, camera, cities, ownership, set()), [])

    def test_map_boundary_and_wrapped_ownership(self):
        world = test_borders.world_map()
        camera = MapCamera(world.width, world.height, False, False, 800, 600)
        cities = [test_borders.city(0, 0, 0)]
        ownership = {(0, 0): 0, (19, 19): 0}
        draws = border_draws(world, camera, cities, ownership, {(0, 0)})
        self.assertEqual(len(draws), 4)
        wrapped = replace(world, wrap_x=True, wrap_y=True)
        draws = border_draws(wrapped, camera, cities, ownership, {(0, 0)})
        self.assertNotIn('NORTHWEST', [draw.direction for draw in draws])

    def test_hilly_border_uses_relief_art_when_both_tiles_are_hilly(self):
        world = test_borders.world_map()
        relief = {(10, 10): 5, (9, 9): 6, (11, 11): 10}
        world = replace(world, tiles=tuple(replace(tile, overlay_terrain=relief.get((tile.x, tile.y), 2))
                                           for tile in world.tiles))
        camera = MapCamera(world.width, world.height, False, False, 800, 600)
        camera.center_on(10, 10)
        cities = [test_borders.city(0, 10, 10)]
        ownership = {(10, 10): 0}
        draws = border_draws(world, camera, cities, ownership, set(ownership))
        self.assertEqual({draw.direction for draw in draws if draw.hilly}, {'NORTHWEST', 'SOUTHEAST'})
