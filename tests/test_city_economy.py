import unittest

from openciv3.city_economy import after_corruption, city_food, city_tile_yields, food_box, growth_turns, production_turns
from openciv3.game_state import GameState
from openciv3.hydrology import Hydrology
import test_game_state


class CityEconomyTests(unittest.TestCase):
    def test_corruption_rounding_minimum_and_anarchy_override(self):
        self.assertEqual((after_corruption(5, 0.5).useful, after_corruption(5, 0.5).lost), (2, 3))
        self.assertEqual(after_corruption(1, 1).useful, 1)
        self.assertEqual(after_corruption(0, 1).useful, 0)
        self.assertEqual(after_corruption(9, 0, disabled=True).lost, 9)
        with self.assertRaises(ValueError):
            after_corruption(5, 1.1)

    def test_growth_rounding_stagnation_and_starvation(self):
        self.assertEqual(growth_turns(0, 20, 3), 7)
        self.assertEqual(growth_turns(2, 20, 3), 6)
        self.assertEqual(growth_turns(20, 20, 3), 0)
        self.assertIsNone(growth_turns(0, 20, 0))
        self.assertIsNone(growth_turns(21, 20, 3))
        self.assertEqual(growth_turns(0, 20, -1), -1)
        self.assertEqual([food_box(size, 6, 12) for size in (6, 7, 12, 13)], [20, 40, 40, 60])

    def test_production_rounding_minimum_and_stalled(self):
        self.assertEqual(production_turns(30, 0, 4), 8)
        self.assertEqual(production_turns(30, 2, 4), 7)
        self.assertEqual(production_turns(30, 100, 4), 1)
        self.assertIsNone(production_turns(30, 100, 0))

    def test_worked_tiles_and_specialists_affect_food(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        city = game.cities[0]
        hydro = Hydrology.from_world(game.world)
        full = city_tile_yields(game, city, hydro)
        food = city_food(game, city, hydro)
        self.assertEqual(food.produced, full.food)
        self.assertEqual(food.consumed, city.size * 2)
        self.assertEqual(food.surplus, full.food - 6)
        for resident in city.residents:
            resident.tile_worked = None
        center_only = city_tile_yields(game, city, hydro)
        self.assertLess(center_only.food, full.food)
        self.assertEqual(city_food(game, city, hydro).turns, -1)

    def test_invalid_worked_tile_is_rejected(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        game.cities[0].residents[0].tile_worked = (1, 0)
        with self.assertRaisesRegex(ValueError, 'invalid tile'):
            city_tile_yields(game, game.cities[0])
