from dataclasses import replace
import unittest

from openciv3.city_production import create_city_unit, advance_unit_production
from openciv3.city_economy import city_production
from openciv3.game_state import GameState
from openciv3.cities import CityBuilding
from openciv3.building_rules import BuildingEffect as E
from openciv3.rules import ExperienceLevel
from openciv3.unit_rules import UnitDomain
import test_cities
import test_game_state


class CityProductionTests(unittest.TestCase):
    def fixture(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        source = test_cities.CityInitializationTests().definition().rules.units[0]
        game.scenario.rules = replace(game.scenario.rules,
            units=(replace(source, shield_cost=10, population_cost=0, domain=UnitDomain.LAND, hp_bonus=1, movement=2),),
            experience_levels=tuple(ExperienceLevel(str(i), i+2, 0) for i in range(4)))
        city = game.cities[0]
        city.select_unit(0)
        return game, city

    def test_completion_creates_owned_regular_unit_and_discards_overflow(self):
        game, city = self.fixture()
        city.shields_stored = 100
        unit = advance_unit_production(game, city, 0)
        self.assertIsNotNone(unit)
        self.assertEqual((unit.owner, unit.nationality, unit.x, unit.y), (city.owner, city.owner, city.x, city.y))
        self.assertEqual((unit.experience, unit.hit_points, unit.movement_remaining), (1, 4, 2))
        self.assertEqual(city.shields_stored, 0)
        game.validate()

    def test_population_cost_waits_until_city_can_survive(self):
        game, city = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, units=(replace(game.scenario.rules.units[0], population_cost=3),))
        city.shields_stored = 100
        estimate = city_production(game, city, 0)
        self.assertEqual((estimate.turns, estimate.population_needed), (None, 4))
        self.assertIsNone(advance_unit_production(game, city, 0))
        self.assertEqual(city.shields_stored, 10)
        game.scenario.rules = replace(game.scenario.rules, units=(replace(game.scenario.rules.units[0], population_cost=2),))
        city.disorder = True
        estimate = city_production(game, city, 0)
        self.assertEqual((estimate.useful, estimate.turns, estimate.population_needed), (0, 1, None))
        self.assertIsNotNone(advance_unit_production(game, city, 0))
        self.assertEqual(city.size, 1)
        game.validate()

    def test_veteran_effects_match_domain_and_cap_rank(self):
        game, city = self.fixture()
        source = test_cities.CityInitializationTests().definition().rules.buildings[0]
        game.scenario.rules = replace(game.scenario.rules, buildings=(replace(source, effects=E.VETERAN_SEA_UNITS),))
        city.buildings = [CityBuilding(0, city.owner)]
        self.assertEqual(create_city_unit(game, city, 0).experience, 1)
        game.scenario.rules = replace(game.scenario.rules, buildings=(replace(source, effects=E.VETERAN_GROUND_UNITS),))
        self.assertEqual(create_city_unit(game, city, 0).experience, 2)
        city.buildings *= 3
        self.assertEqual(create_city_unit(game, city, 0).experience, 3)
        game.scenario.rules = replace(game.scenario.rules, buildings=(
            replace(source, effects=E.VETERAN_GROUND_UNITS, unit_production_effects=E(0)),
        ))
        self.assertEqual(create_city_unit(game, city, 0).experience, 1)

    def test_disorder_does_not_accumulate_shields(self):
        game, city = self.fixture()
        city.disorder = True
        city.shields_stored = 3
        self.assertIsNone(advance_unit_production(game, city, 0))
        self.assertEqual(city.shields_stored, 3)
