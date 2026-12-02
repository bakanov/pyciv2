from dataclasses import replace
import unittest

from openciv3.game_state import GameState
from openciv3.city_economy import city_production
from openciv3.city_production import advance_building_production
from openciv3.city_labels import city_labels
from openciv3.inflows import Inflow
from openciv3.building_rules import BuildingEffect
import test_cities
import test_game_state


class BuildingProductionTests(unittest.TestCase):
    def fixture(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        source = test_cities.CityInitializationTests().definition().rules.buildings[0]
        game.scenario.rules = replace(game.scenario.rules,
            buildings=(replace(source, name='Temple', cost=8, effects=BuildingEffect.RELIGIOUS),))
        city = game.cities[0]
        city.select_building(0)
        return game, city

    def test_building_cost_uses_traits_and_remaining_shields(self):
        game, city = self.fixture()
        civs = list(game.scenario.civilizations)
        civs[city.owner] = replace(civs[city.owner], traits=('Religious',))
        game.scenario.civilizations = tuple(civs)
        city.shields_stored = 35
        production = city_production(game, city, 0)
        self.assertEqual(production.cost, 40)
        self.assertGreater(production.useful, 0)
        self.assertEqual(production.turns, max(1, (5 + production.useful - 1) // production.useful))
        self.assertTrue(city_labels(game)[city.id].production.startswith('Temple : '))
        game.validate()

    def test_switches_keep_only_one_target_and_preserve_shields(self):
        game, city = self.fixture()
        city.shields_stored = 17
        city.select_inflow(Inflow.WEALTH)
        self.assertEqual((city.producing_unit, city.producing_building), (None, None))
        city.select_unit(0)
        self.assertEqual((city.producing_building, city.producing_inflow), (None, None))
        city.select_building(0)
        self.assertEqual((city.producing_unit, city.producing_inflow, city.shields_stored), (None, None, 17))

    def test_invalid_building_and_conflicting_targets_are_rejected(self):
        game, city = self.fixture()
        city.producing_building = -1
        with self.assertRaisesRegex(ValueError, 'building index'):
            city_production(game, city, 0)
        city.select_building(0)
        city.producing_unit = 0
        with self.assertRaisesRegex(ValueError, 'simultaneously'):
            game.validate()

    def test_disorder_stalls_building_and_palace_needs_map_rules(self):
        game, city = self.fixture()
        city.disorder = True
        self.assertIsNone(city_production(game, city, 0).turns)
        game.scenario.rules = replace(game.scenario.rules, buildings=(replace(game.scenario.rules.buildings[0],
            effects=BuildingEffect.CENTER_OF_EMPIRE),))
        game.scenario.world_size = None
        with self.assertRaisesRegex(ValueError, 'optimal'):
            city_production(game, city, 0)


    def test_population_cost_blocks_completion_until_city_can_survive(self):
        game, city = self.fixture()
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, buildings=(replace(rules.buildings[0], population_cost=city.size),))
        cost = city_production(game, city, 0).cost
        city.shields_stored = cost
        estimate = city_production(game, city, 0)
        self.assertEqual((estimate.turns, estimate.population_needed), (None, city.size + 1))
        self.assertIsNone(advance_building_production(game, city, 0))
        self.assertEqual(city.shields_stored, cost)
        city.residents.append(replace(city.residents[0], tile_worked=None))
        self.assertIsNotNone(advance_building_production(game, city, 0))
        self.assertEqual(city.size, 1)
        self.assertEqual(city.shields_stored, 0)
