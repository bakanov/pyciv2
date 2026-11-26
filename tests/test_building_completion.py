from dataclasses import replace
import unittest

from openciv3.city_production import advance_building_production, select_most_expensive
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
        self.assertIsNotNone(advance_building_production(game, city, 0))
        self.assertIn(0, game.great_wonders_built)
        self.assertEqual((rival.producing_building, rival.shields_stored), (1, 33))

    def test_fallback_to_wealth_and_duplicate_completion_prevented(self):
        game, city = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, units=())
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
