from dataclasses import replace
import unittest

from openciv3.city_production import WonderRaceLoss, advance_building_production
from openciv3.building_rules import BuildingEffect as E
from openciv3.inflows import Inflow
import test_production_eligibility


class BuildingCompletionTests(unittest.TestCase):
    def fixture(self):
        game, city, building = test_production_eligibility.BuildingEligibilityTests().fixture()
        game.scenario.rules = replace(game.scenario.rules, buildings=(replace(building, cost=5),))
        city.select_building(0)
        return game, city

    def test_completion_records_owner_year_and_discards_overflow(self):
        game, city = self.fixture()
        game.year = -1200
        city.shields_stored = 999
        built = advance_building_production(game, city, 0)
        self.assertIsNotNone(built)
        self.assertEqual((built.building, built.built_by, built.year, built.total_culture), (0, city.owner, -1200, 0))
        self.assertEqual((city.shields_stored, city.producing_building), (0, None))
        game.validate()

    def test_wonder_completion_redirects_rival_without_losing_shields(self):
        game, city = self.fixture()
        building = game.scenario.rules.buildings[0]
        game.scenario.rules = replace(game.scenario.rules, units=(), buildings=(replace(building, effects=E.WONDER),
            replace(building, name='Alternative', cost=100)))
        rival = replace(city, id=1, owner=1, x=14, buildings=[], residents=list(city.residents), shields_stored=33)
        game.cities.append(rival)
        city.shields_stored = 999
        losses: list[WonderRaceLoss] = []
        self.assertIsNotNone(advance_building_production(game, city, 0, wonder_race_losses=losses))
        self.assertIn(0, game.great_wonders_built)
        self.assertEqual((rival.producing_building, rival.shields_stored), (1, 33))
        self.assertEqual(losses, [WonderRaceLoss(rival.owner, rival.name, building.name, 'Alternative')])

    def test_scientific_wonder_adds_two_free_advances_once(self):
        game, city = self.fixture()
        building = game.scenario.rules.buildings[0]
        wonder = replace(building, effects=E.WONDER | E.TWO_FREE_ADVANCES,
                         gain_in_every_city=-1, gain_in_every_city_on_continent=-1)
        game.scenario.rules = replace(game.scenario.rules, buildings=(wonder,))
        player = game.players[city.owner]
        player.free_technologies = 1
        self.assertIsNone(advance_building_production(game, city, 0))
        self.assertEqual(player.free_technologies, 1)

        city.shields_stored = 999
        self.assertIsNotNone(advance_building_production(game, city, 0))
        self.assertEqual(player.free_technologies, 3)
        city.select_building(0)
        self.assertIsNone(advance_building_production(game, city, 0))
        self.assertEqual(player.free_technologies, 3)

    def test_fallback_to_wealth_and_duplicate_completion_prevented(self):
        game, city = self.fixture()
        rules = game.scenario.rules
        settings = replace(rules.global_rules[0], shields_cost_per_gold=4)
        game.scenario.rules = replace(rules, units=(), global_rules=(settings,))
        city.shields_stored = 999
        advance_building_production(game, city, 0)
        city.select_building(0)
        city.shields_stored = 9
        self.assertIsNone(advance_building_production(game, city, 0))
        self.assertEqual(len(city.buildings), 1)
        self.assertEqual((city.producing_inflow, city.shields_stored), (Inflow.WEALTH, 9))

    def test_disorder_stalls_incomplete_building(self):
        game, city = self.fixture()
        city.disorder = True
        city.shields_stored = 4
        self.assertIsNone(advance_building_production(game, city, 0))
        self.assertEqual(city.shields_stored, 4)
        self.assertEqual(city.buildings, [])
