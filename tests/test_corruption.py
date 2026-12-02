from dataclasses import replace
import unittest

from openciv3.corruption import corruption_fraction, corruption_levels
from openciv3.city_economy import city_production
from openciv3.game_state import GameState
from openciv3.world_size import WorldSize
import test_game_state


class CorruptionTests(unittest.TestCase):
    def test_distance_rank_and_caps(self):
        self.assertAlmostEqual(corruption_fraction(4, 20, 1, 5, 2, 10, 0, 0), 0.3)
        self.assertAlmostEqual(corruption_fraction(100, 20, 100, 5, 3, 10, 0, 0), 0.9)
        self.assertAlmostEqual(corruption_fraction(100, 20, 100, 5, 3, 10, 1, 1), 0.1)
        self.assertAlmostEqual(corruption_fraction(100, 20, 100, 5, 3, 10, 2, 1), 0)
        self.assertLess(corruption_fraction(4, 20, 1, 5, 2, 10, 1, 0), 0.3)

    def test_communal_uses_shared_distance_and_rank(self):
        first = corruption_fraction(1, 20, 0, 8, 5, 20, 0, 0)
        self.assertAlmostEqual(first, 0.3125 + 0.1)
        self.assertEqual(first, corruption_fraction(18, 20, 7, 8, 5, 20, 0, 0))

    def test_missing_world_rules_are_not_silently_defaulted(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        game.scenario.world_size = None
        with self.assertRaisesRegex(ValueError, 'world-size'):
            corruption_levels(game)

    def test_capital_corruption_and_production_anarchy(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        game.scenario.world_size = WorldSize(20, 100, 'Standard', 20, 4, 4, 20)
        city = game.cities[0]
        gov = game.players[city.owner].government
        governments = list(game.scenario.rules.governments)
        governments[gov] = replace(governments[gov], corruption=2, transition_type=False)
        game.scenario.rules = replace(game.scenario.rules, governments=tuple(governments))
        levels = corruption_levels(game)
        self.assertEqual(levels[city.id], 0)
        normal = city_production(game, city, levels[city.id])
        self.assertEqual(normal.useful, normal.gross)
        self.assertGreater(normal.useful, 0)
        governments[gov] = replace(governments[gov], transition_type=True)
        game.scenario.rules = replace(game.scenario.rules, governments=tuple(governments))
        stalled = city_production(game, city, levels[city.id])
        self.assertEqual(stalled.useful, 0)
        self.assertIsNone(stalled.turns)
