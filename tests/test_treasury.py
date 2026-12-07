from dataclasses import replace
from random import Random
import unittest

from openciv3.treasury import settle_treasury, settle_treasury_state
from openciv3.player_economy import player_commerce
from openciv3.research import advance_research
from openciv3.cities import CityBuilding
from openciv3.unit_rules import UnitDomain, UnitOrder
import test_player_economy
import test_cities


class TreasuryTests(unittest.TestCase):
    def fixture(self):
        game,player = test_player_economy.PlayerEconomyTests().fixture()
        city = game.cities[0]
        city.buildings.clear()
        governments = list(game.scenario.rules.governments)
        governments[player.government] = replace(governments[player.government],transition_type=False)
        game.scenario.rules = replace(game.scenario.rules,governments=tuple(governments))
        return game,player

    def test_solvent_income_and_science_snapshot(self):
        game,player = self.fixture()
        player.gold = 1000
        expected = player_commerce(game,player)
        result = settle_treasury(game,player,rng=Random(0))
        self.assertEqual(result.net_gold,expected.net_gold)
        self.assertEqual(player.gold,1000+expected.net_gold)
        self.assertEqual(player.last_gold_per_turn,expected.net_gold)
        self.assertEqual(result.science_income,expected.beakers)
        self.assertEqual(result.removed_units,())
        before = player.beakers
        advance_research(game,player,income=result.science_income)
        self.assertEqual(player.beakers,before+expected.beakers)

    def test_insolvency_removes_excess_units_without_disband_shields(self):
        game,player = self.fixture()
        player.gold = 0
        player.science_rate,player.tax_rate,player.luxury_rate = 10,0,0
        before = game.cities[0].shields_stored
        result = settle_treasury(game,player,rng=Random(1))
        self.assertEqual(len(result.removed_units),8)
        self.assertEqual(len(game.units),2)
        self.assertEqual(game.cities[0].shields_stored,before)
        self.assertGreaterEqual(player.gold,0)
        game.validate()

    def test_robust_treasury_pays_the_shortfall_without_disbanding_the_last_guard(self):
        game, player = self.fixture()
        rules = game.scenario.rules
        soldier = replace(rules.units[0], defense=1, domain=UnitDomain.LAND, orders=UnitOrder(0))
        game.scenario.rules = replace(rules, units=(soldier, *rules.units[1:]))
        capital = game.cities[0]
        guard = game.units[0]
        game.units[0] = replace(guard, x=capital.x, y=capital.y)
        for index, unit in enumerate(game.units[1:], 1):
            game.units[index] = replace(unit, x=capital.x + 2, y=capital.y)
        player.science_rate, player.tax_rate, player.luxury_rate = 0, 10, 0
        income = player_commerce(game, player).net_gold
        self.assertLess(income, 0)
        player.gold = -income - 1

        _, settled, result = settle_treasury_state(game, player, rng=Random(1), recovery=True)

        self.assertEqual(len(result.removed_units), 1)
        self.assertNotIn(guard.id, result.removed_units)
        self.assertGreaterEqual(settled.gold, 0)

    def test_insolvency_keeps_units_exempt_from_support(self):
        game, player = self.fixture()
        rules = game.scenario.rules
        exempt, captive = game.units[:2]
        exempt.prototype = len(rules.units)
        captive.nationality = 1
        game.scenario.rules = replace(rules, units=(*rules.units, replace(rules.units[0], require_support=False)))
        player.gold = 0
        player.science_rate, player.tax_rate, player.luxury_rate = 10, 0, 0
        self.assertEqual(player_commerce(game, player).unit_support, 12)
        result = settle_treasury(game, player, rng=Random(1))
        self.assertEqual(len(result.removed_units), 6)
        self.assertIn(exempt, game.units)
        self.assertIn(captive, game.units)

    def test_insolvency_counts_cargo_removed_with_its_transport(self):
        game, player = self.fixture()
        rules = game.scenario.rules
        transport = game.units[0]
        transport.prototype = len(rules.units)
        ship = replace(rules.units[0], domain=UnitDomain.SEA, capacity=3, orders=UnitOrder.UNLOAD)
        game.scenario.rules = replace(rules, units=(*rules.units, ship))
        for unit in game.units[1:4]:
            unit.transported_by = transport.id
        player.gold = 0
        player.science_rate, player.tax_rate, player.luxury_rate = 10, 0, 0
        result = settle_treasury(game, player, rng=Random(2))
        self.assertEqual(result.removed_units[0], transport.id)
        self.assertTrue({1, 2, 3}.issubset(result.removed_units))
        self.assertEqual(len(result.removed_units), 8)
        self.assertEqual(len(game.units), 2)
        game.validate()

    def test_spending_cuts_science_before_luxuries(self):
        game,player = self.fixture()
        game.units.clear()
        player.gold = 0
        player.science_rate,player.tax_rate,player.luxury_rate = 5,0,5
        source = test_cities.CityInitializationTests().definition().rules.buildings[0]
        # Use a maintenance cost that requires both slider categories to fall.
        player.science_rate,player.tax_rate,player.luxury_rate = 0,10,0
        all_tax = player_commerce(game,player).net_gold
        self.assertGreater(all_tax,0)
        game.scenario.rules = replace(game.scenario.rules,buildings=(replace(source,effects=0,maintenance_cost=all_tax),))
        game.cities[0].buildings = [CityBuilding(0,player.civilization)]
        player.science_rate,player.tax_rate,player.luxury_rate = 5,0,5
        original_science = player_commerce(game,player).beakers
        result = settle_treasury(game,player,rng=Random(0))
        self.assertEqual(result.science_cuts,5)
        self.assertGreater(result.luxury_cuts,0)
        self.assertEqual(result.science_income,original_science)
        self.assertEqual(player.science_rate+player.tax_rate+player.luxury_rate,10)
        self.assertGreaterEqual(player.gold,0)

    def test_unpayable_maintenance_reports_failure(self):
        game,player = self.fixture()
        game.units.clear()
        player.gold = 0
        player.science_rate,player.tax_rate,player.luxury_rate = 0,10,0
        source = test_cities.CityInitializationTests().definition().rules.buildings[0]
        game.scenario.rules = replace(game.scenario.rules,buildings=(replace(source,effects=0,maintenance_cost=10000),))
        game.cities[0].buildings = [CityBuilding(0,player.civilization)]
        with self.assertRaisesRegex(ValueError,'insolvent'):
            settle_treasury(game,player,rng=Random(0))
        self.assertEqual(player.gold,0)

    def test_spending_cuts_reach_city_commerce_with_a_detached_player(self):
        game, player = self.fixture()
        game.units.clear()
        player.gold = 0
        player.science_rate, player.tax_rate, player.luxury_rate = 10, 0, 0
        source = test_cities.CityInitializationTests().definition().rules.buildings[0]
        game.scenario.rules = replace(game.scenario.rules, buildings=(replace(source, effects=0, maintenance_cost=1),))
        game.cities[0].buildings = [CityBuilding(0, player.civilization)]

        updated, budget, result = settle_treasury_state(game, replace(player), rng=Random(0))

        self.assertGreater(result.science_cuts, 0)
        self.assertGreaterEqual(budget.gold, 0)
        self.assertEqual(updated.players[budget.civilization].science_rate, budget.science_rate)

    def test_barbarian_finance_is_noop(self):
        game,player = self.fixture()
        barbarian = game.players[0]
        before = replace(barbarian)
        result = settle_treasury(game,barbarian,rng=Random(0))
        self.assertEqual(result.net_gold,0)
        self.assertEqual(barbarian,before)
