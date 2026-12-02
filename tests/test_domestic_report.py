from dataclasses import replace
import unittest
from openciv3.domestic_report import domestic_report
from openciv3.cities import CitizenMood
from openciv3.inflows import Inflow
from openciv3.diplomacy import Relationship
from openciv3.recurring_deals import RecurringDeal, DealType as T, DealKind as K, DealDirection as D
import test_player_economy


class DomesticReportTests(unittest.TestCase):
    def test_totals_reconcile_including_diplomatic_payments(self):
        game, player = test_player_economy.PlayerEconomyTests().fixture()
        game.diplomacy.relationships[player.civilization, 99] = Relationship(deals=[
            RecurringDeal(T.GOLD, K.GOLD_PER_TURN, D.INBOUND, gold=7),
            RecurringDeal(T.GOLD, K.GOLD_PER_TURN, D.OUTBOUND, gold=3)])
        report = domestic_report(game, player.civilization)
        self.assertEqual(report.income - report.expenses, report.commerce.net_gold)
        self.assertEqual(report.commerce.from_other_civilizations, 7)
        self.assertEqual(report.commerce.to_other_civilizations, 3)
        self.assertEqual(report.treasury, player.gold)

    def test_city_snapshot_retains_values_and_resident_details(self):
        game, player = test_player_economy.PlayerEconomyTests().fixture()
        city = game.cities[0]
        game.scenario.rules = replace(game.scenario.rules, global_rules=(replace(game.scenario.rules.global_rules[0], shields_cost_per_gold=2),))
        city.select_inflow(Inflow.WEALTH)
        city.residents[0].mood = CitizenMood.UNHAPPY
        report = domestic_report(game, player.civilization)
        row = report.cities[0]
        self.assertEqual(row.production_name, 'Wealth')
        self.assertEqual(row.production_caption, 'Wealth\nOngoing')
        self.assertEqual(row.food.consumed, city.size * 2)
        self.assertEqual(row.residents[0][1], CitizenMood.CONTENT)
        self.assertEqual(city.residents[0].mood, CitizenMood.UNHAPPY)
        self.assertEqual(row.beakers + row.taxes + report.commerce.happiness, row.useful_commerce)
        city.name = 'Renamed'
        city.residents.clear()
        self.assertNotEqual(row.name, domestic_report(game, player.civilization).cities[0].name)
        self.assertGreater(len(row.residents), 0)

    def test_foreign_cities_excluded(self):
        game, player = test_player_economy.PlayerEconomyTests().fixture()
        own = game.cities[0]
        other = next(p for p in game.players if not p.barbarian and p.civilization != player.civilization)
        game.cities.append(replace(own, id=999, owner=other.civilization, name='Foreign'))
        self.assertEqual([r.id for r in domestic_report(game, player.civilization).cities], [own.id])
