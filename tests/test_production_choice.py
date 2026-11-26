from dataclasses import replace
from random import Random
import unittest

from civ3_ai.production_ai import choose_production
from openciv3.inflows import Inflow, WealthRule
from openciv3.unit_rules import UnitOrder
import test_unit_production
import test_production_eligibility


class ProductionChoiceTests(unittest.TestCase):
    def choose(self, game, city, seed=7):
        return choose_production(game, city, 0, rng=Random(seed), reserved_settlements=frozenset(),
                                 unescorted_settler=False, worker_types=frozenset())

    def test_seeded_choice_is_read_only_and_apply_preserves_shields(self):
        game, city, unit = test_unit_production.UnitProductionTests().fixture()
        governments = tuple(replace(government, transition_type=False) for government in game.scenario.rules.governments)
        game.scenario.rules = replace(game.scenario.rules, governments=governments,
            units=(replace(unit, attack=2, defense=2, shield_cost=1, population_cost=0, orders=UnitOrder(0)),), buildings=())
        city.select_inflow(Inflow.WEALTH)
        city.shields_stored = 9
        before_units = list(game.units)
        first = self.choose(game, city)
        self.assertEqual(first, self.choose(game, city))
        self.assertEqual(first.kind, 'unit')
        self.assertEqual(city.producing_inflow, Inflow.WEALTH)
        self.assertEqual(game.units, before_units)
        first.apply(city)
        self.assertEqual((city.producing_unit, city.shields_stored), (0, 9))

    def test_no_legal_units_or_buildings_falls_back_to_wealth(self):
        game, city, _ = test_unit_production.UnitProductionTests().fixture()
        game.scenario.rules = replace(game.scenario.rules, units=(), buildings=())
        city.select_inflow(Inflow.WEALTH)
        self.assertEqual(self.choose(game, city).kind, 'wealth')
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, global_rules=(
            replace(rules.global_rules[0], wealth=WealthRule.UNAVAILABLE),
        ))
        choice = self.choose(game, city)
        self.assertEqual(choice.kind, 'idle')
        choice.apply(city)
        self.assertIsNone(city.producing_inflow)

    def test_building_selection_and_weak_economy_wealth_preference(self):
        game, city, building = test_production_eligibility.BuildingEligibilityTests().fixture()
        game.scenario.rules = replace(game.scenario.rules, units=(),
            governments=tuple(replace(government, transition_type=False) for government in game.scenario.rules.governments),
            buildings=(replace(building, cost=1, culture=0, content_faces=0, maintenance_cost=2),))
        city.producing_unit = None
        choice = self.choose(game, city)
        self.assertEqual(choice.kind, 'building')
        choice.apply(city)
        self.assertEqual(city.producing_building, 0)
        player = game.players[city.owner]
        player.gold, player.science_rate, player.luxury_rate = 0, 0, 0
        self.assertEqual(self.choose(game, city).kind, 'wealth')
