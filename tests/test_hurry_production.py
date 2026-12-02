from dataclasses import replace
import unittest

from openciv3.hurry_production import hurry_quote, hurry_production
from openciv3.city_production import advance_unit_production
from openciv3.inflows import Inflow
import test_city_production


class HurryProductionTests(unittest.TestCase):
    def fixture(self, mode=2):
        game,city = test_city_production.CityProductionTests().fixture()
        rules = game.scenario.rules
        game.scenario.rules = replace(rules,governments=tuple(replace(g,hurrying=mode) for g in rules.governments),
            global_rules=(replace(rules.global_rules[0],shield_value_in_gold=4,citizen_value_in_shields=20,
                                  turn_penalty_for_each_hurry_sacrifice=20),))
        game.players[city.owner].gold = 1000
        return game,city

    def test_gold_empty_box_doubles_cost_and_completes_only_shield_box(self):
        game,city = self.fixture()
        city.shields_stored = 0
        quote = hurry_quote(game,city)
        self.assertEqual(quote.gold,80)
        self.assertIsNone(quote.population_needed)
        before = len(game.units)
        hurry_production(game,city,quote)
        self.assertEqual(game.players[city.owner].gold,920)
        self.assertEqual(city.shields_stored,10)
        self.assertEqual(len(game.units),before)
        with self.assertRaises(ValueError): hurry_production(game,city,quote)

    def test_partial_shields_and_stale_quote(self):
        game,city = self.fixture()
        city.shields_stored = 2
        quote = hurry_quote(game,city)
        self.assertEqual(quote.gold,32)
        city.shields_stored = 3
        with self.assertRaises(ValueError): hurry_production(game,city,quote)
        self.assertEqual(game.players[city.owner].gold,1000)

    def test_population_sacrifice_and_unhappiness(self):
        game,city = self.fixture(1)
        city.shields_stored = 1
        quote = hurry_quote(game,city)
        self.assertEqual((quote.population,quote.unhappiness),(1,20))
        old = city.size
        hurry_production(game,city,quote)
        self.assertEqual(city.size,old-1)
        self.assertEqual(city.pop_rush_unhappiness_turns,20)
        self.assertEqual(city.shields_stored,10)
        game.validate()

    def test_population_cost_is_evaluated_after_forced_labor(self):
        game, city = self.fixture(1)
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, units=(replace(rules.units[0], population_cost=2),))
        city.shields_stored = 9
        self.assertEqual(city.size, 3)

        quote = hurry_quote(game, city)
        self.assertEqual((quote.population, quote.population_needed), (1, 3))
        self.assertIn('population 3', quote.completion_warning())
        hurry_production(game, city, quote)

        self.assertEqual(city.size, 2)
        self.assertIsNone(advance_unit_production(game, city, 0))
        self.assertEqual(city.shields_stored, 10)

    def test_unavailable_cases_do_not_mutate(self):
        for reason in ('disorder','gold','wealth','government','population'):
            game,city = self.fixture(1 if reason == 'population' else 0 if reason == 'government' else 2)
            city.shields_stored = 1
            if reason == 'disorder': city.disorder = True
            elif reason == 'gold': game.players[city.owner].gold = 0
            elif reason == 'wealth': city.select_inflow(Inflow.WEALTH)
            elif reason == 'population': city.residents[:] = city.residents[:1]
            before = city.size,city.shields_stored,game.players[city.owner].gold
            with self.assertRaises(ValueError): hurry_quote(game,city)
            self.assertEqual((city.size,city.shields_stored,game.players[city.owner].gold),before)

    def test_wonders_cannot_be_hurried(self):
        from openciv3.building_rules import BuildingEffect
        import test_production_eligibility
        game,city,building = test_production_eligibility.BuildingEligibilityTests().fixture()
        city.select_building(0)
        for flag in (BuildingEffect.WONDER,BuildingEffect.SMALL_WONDER):
            game.scenario.rules = replace(game.scenario.rules,buildings=(replace(building,effects=flag),))
            with self.assertRaisesRegex(ValueError,'Wonders'):
                hurry_quote(game,city)
