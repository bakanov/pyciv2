from dataclasses import replace
import unittest

from openciv3.inflows import Inflow, WealthRule, wealth_commerce
from openciv3.json_rules import decode_wealth
from openciv3.game_state import GameState
from openciv3.city_economy import city_commerce, city_production
from openciv3.city_labels import city_labels
from openciv3.player_economy import player_commerce
from openciv3.rules import Technology, TechnologyEffect
import test_game_state


class InflowTests(unittest.TestCase):
    def test_wealth_rounding_minimum_and_double_effect(self):
        self.assertEqual([wealth_commerce(n, 4, False) for n in (0, 1, 6, 10, 14)], [1, 1, 2, 2, 4])
        self.assertEqual(wealth_commerce(10, 4, True), 5)
        self.assertEqual(wealth_commerce(5, 5, True), 2)
        with self.assertRaises(ValueError):
            wealth_commerce(1, 0, False)

    def test_wealth_flows_into_treasury_and_label_without_completion(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        game.scenario.rules = replace(game.scenario.rules,
            global_rules=(replace(game.scenario.rules.global_rules[0], shields_cost_per_gold=4),))
        city = game.cities[0]
        player = game.players[city.owner]
        before = player_commerce(game, player)
        city.select_inflow(Inflow.WEALTH)
        game.validate()
        result = player_commerce(game, player)
        self.assertGreater(result.wealth, 0)
        self.assertEqual(result.net_gold - before.net_gold, result.wealth)
        self.assertEqual(city_labels(game)[city.id].production, 'Wealth : --')
        self.assertIsNone(city_production(game, city, 0).turns)
        self.assertIsNone(city_production(game, city, 0).cost)

    def test_known_technology_doubles_wealth_and_disorder_retains_minimum(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        city = game.cities[0]
        player = game.players[city.owner]
        city.select_inflow(Inflow.WEALTH)
        tech = Technology('Economics', '', 1, 0, 0, 0, 0, (), TechnologyEffect.DOUBLE_WEALTH, 0)
        game.scenario.rules = replace(game.scenario.rules, technologies=(tech,),
            global_rules=(replace(game.scenario.rules.global_rules[0], shields_cost_per_gold=1),))
        player.known_technologies.discard(0)
        normal = city_commerce(game, city, 0).wealth
        player.known_technologies.add(0)
        self.assertEqual(city_commerce(game, city, 0).wealth, normal * 2)
        city.disorder = True
        self.assertEqual(city_commerce(game, city, 0).wealth, 1)

    def test_wealth_without_a_configured_calculation_has_no_yield(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        city = game.cities[0]
        city.select_inflow(Inflow.WEALTH)
        rules = game.scenario.rules
        wealth = decode_wealth({'inflows': [{'name': 'Wealth', 'localYield': []}]})
        self.assertIs(wealth, WealthRule.NO_YIELD)
        game.scenario.rules = replace(rules, global_rules=(replace(rules.global_rules[0], wealth=wealth),))
        self.assertEqual(city_commerce(game, city, 0).wealth, 0)

    def test_localized_wealth_uses_the_builtin_calculation(self):
        name = 'Благосостояние'
        root = {'inflows': [{'name': name, 'localYield': [
            {'yieldType': 'commerce', 'yieldCalculation': 'inflows.result.благосостояние.commerce'},
        ]}]}
        self.assertIs(Inflow.from_legacy_name(name), Inflow.WEALTH)
        self.assertIs(decode_wealth(root), WealthRule.COMMERCE)

    def test_ambiguous_production_is_rejected(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        city = game.cities[0]
        city.producing_unit = 0
        city.producing_inflow = Inflow.WEALTH
        with self.assertRaisesRegex(ValueError, 'simultaneously'):
            game.validate()
