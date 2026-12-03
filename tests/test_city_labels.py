import unittest
from openciv3.city_labels import city_labels, format_label
from openciv3.game_state import GameState
from openciv3.world_size import WorldSize
import test_game_state


class CityLabelTests(unittest.TestCase):
    def test_stalled_starving_empty_and_capital_text(self):
        label = format_label('Rome', 6, True, -1, None, None)
        self.assertEqual((label.name, label.production, label.population), ('Rome : - -', '-- : --', '6'))
        self.assertTrue(label.starving)
        self.assertTrue(label.capital)
        label = format_label('Rome', 6, False, None, 'Settler', None)
        self.assertEqual(label.production, 'Settler : --')
        self.assertFalse(label.starving)
        label = format_label('Rome', 6, False, 7, 'Settler', 12)
        self.assertEqual((label.name, label.production), ('Rome : 7', 'Settler : 12'))

    def test_model_uses_city_state_and_recalculates_changes(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        game.scenario.world_size = WorldSize(20, 100, 'Standard', 20, 4, 4, 20)
        before = city_labels(game)[0]
        self.assertEqual(before.population, '3')
        self.assertEqual(city_labels(game, city_ids=frozenset({0})), {0: before})
        self.assertEqual(city_labels(game, city_ids=frozenset()), {})
        game.cities[0].name = 'Renamed'
        game.cities[0].producing_unit = None
        after = city_labels(game)[0]
        self.assertTrue(after.name.startswith('Renamed : '))
        self.assertEqual(after.production, '-- : --')
