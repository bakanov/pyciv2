from dataclasses import replace
import unittest

from openciv3.city_render import city_draws, city_graphics
from openciv3.game_state import GameState
from openciv3.map_view import MapCamera
from openciv3.cities import CityBuilding
import test_game_state


class CityRenderTests(unittest.TestCase):
    def test_size_thresholds_and_town_only_walls(self):
        for size, rank, walls in ((1, 0, True), (6, 0, True), (7, 1, False), (12, 1, False), (13, 2, False)):
            graphics = city_graphics(size, 2, 6, 12, True)
            self.assertEqual((graphics.size_rank, graphics.era, graphics.walls), (rank, 2, walls))
        self.assertFalse(city_graphics(3, 0, 6, 12, False).walls)

    def fixture(self):
        state = GameState.from_scenario(test_game_state.GameStateTests().definition())
        camera = MapCamera(state.world.width, state.world.height, False, False, 800, 600)
        camera.center_on(10, 10)
        return state, camera

    def test_position_era_and_exploration(self):
        state, camera = self.fixture()
        state.players[2].era = 3
        draw = city_draws(state, camera)[0]
        x, y = camera.screen_position(10, 10)
        self.assertEqual((draw.city, draw.graphics.era, draw.x, draw.y), (0, 3, x - 83, y - 47.5))
        state.visibility[state.human_player].known.clear()
        self.assertEqual(city_draws(state, camera), [])

    def test_building_bombard_defense_grants_walls(self):
        state, camera = self.fixture()
        import test_cities
        rules = test_cities.CityInitializationTests().definition().rules
        state.scenario.rules = replace(state.scenario.rules, buildings=(replace(rules.buildings[0], bombard_defense=8),))
        state.cities[0].walls = False
        state.cities[0].buildings = [CityBuilding(0, 2)]
        self.assertTrue(city_draws(state, camera)[0].graphics.walls)
        state.cities[0].buildings.clear()
        self.assertFalse(city_draws(state, camera)[0].graphics.walls)

    def test_wrapped_cities_draw_multiple_copies_and_empty_cities_are_hidden(self):
        state, camera = self.fixture()
        state.world = replace(state.world, wrap_x=True, wrap_y=True)
        camera.viewport_width = 3000
        camera.viewport_height = 1500
        self.assertGreater(len(city_draws(state, camera)), 1)
        state.cities[0].residents.clear()
        self.assertEqual(city_draws(state, camera), [])

    def test_wonder_granted_walls_disappear_when_wonder_is_obsolete(self):
        from openciv3.building_rules import BuildingEffect
        import test_cities
        state, camera = self.fixture()
        building = test_cities.CityInitializationTests().definition().rules.buildings[0]
        wall = replace(building, bombard_defense=8, effects=BuildingEffect(0))
        wonder = replace(building, bombard_defense=0, effects=BuildingEffect.WONDER,
                         gain_in_every_city=0, gain_in_every_city_on_continent=-1, rendered_obsolete_by=3)
        state.scenario.rules = replace(state.scenario.rules, buildings=(wall, wonder))
        city = state.cities[0]
        city.walls = False
        city.buildings = [CityBuilding(1, city.owner)]
        state.players[city.owner].known_technologies.discard(3)
        self.assertTrue(city_draws(state, camera)[0].graphics.walls)
        state.players[city.owner].known_technologies.add(3)
        self.assertFalse(city_draws(state, camera)[0].graphics.walls)
