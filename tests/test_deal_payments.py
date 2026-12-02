from random import Random
import unittest
from openciv3.diplomacy import Relationship
from openciv3.diplomacy_actions import declare_war
from openciv3.player_economy import player_commerce
from openciv3.recurring_deals import RecurringDeal, DealType as T, DealKind as K, DealDirection as D
from openciv3.treasury import settle_treasury
import test_treasury


class DealPaymentTests(unittest.TestCase):
    def fixture(self):
        game, player = test_treasury.TreasuryTests().fixture()
        other = next(p for p in game.players if not p.barbarian and p.civilization != player.civilization)
        other.included = True
        game.diplomacy.relationships[player.civilization, other.civilization] = Relationship()
        game.diplomacy.relationships[other.civilization, player.civilization] = Relationship()
        return game, player, other

    def test_net_payments_flow_through_treasury_without_changing_science(self):
        game, player, other = self.fixture()
        player.gold = 1000
        before = player_commerce(game, player)
        income = RecurringDeal(T.GOLD, K.GOLD_PER_TURN, D.INBOUND, gold=17)
        expense = RecurringDeal(T.GOLD, K.GOLD_PER_TURN, D.OUTBOUND, gold=5)
        game.diplomacy.relationships[player.civilization, other.civilization].deals.extend((income, expense))
        game.diplomacy.relationships[other.civilization, player.civilization].deals.extend((income.counterpart(), expense.counterpart()))
        after = player_commerce(game, player)
        self.assertEqual((after.from_other_civilizations, after.to_other_civilizations), (17, 5))
        self.assertEqual(after.net_gold, before.net_gold + 12)
        self.assertEqual(after.beakers, before.beakers)
        result = settle_treasury(game, player, rng=Random(0))
        self.assertEqual(player.gold, 1000 + before.net_gold + 12)
        self.assertEqual(result.science_income, before.beakers)

    def test_cityless_treasury_suspends_payments_until_a_city_is_owned(self):
        game, player, other = self.fixture()
        deal = RecurringDeal(T.GOLD, K.GOLD_PER_TURN, D.INBOUND, gold=9)
        game.diplomacy.relationships[player.civilization, other.civilization].deals.append(deal)
        game.diplomacy.relationships[other.civilization, player.civilization].deals.append(deal.counterpart())
        cities = game.cities.copy()
        game.cities.clear()
        other.gold = 0
        self.assertEqual(player_commerce(game, player).from_other_civilizations, 0)
        self.assertEqual(player_commerce(game, other).to_other_civilizations, 0)
        result = settle_treasury(game, other, rng=Random(0))
        self.assertEqual((other.gold, result.net_gold, result.removed_units), (0, 0, ()))
        self.assertEqual((result.science_cuts, result.luxury_cuts), (0, 0))
        game.cities.extend(cities)
        self.assertEqual(player_commerce(game, player).from_other_civilizations, 9)
        declare_war(game, player.civilization, other.civilization, rng=Random(0))
        self.assertEqual(player_commerce(game, player).from_other_civilizations, 0)
        self.assertTrue(all(not relation.deals for relation in game.diplomacy.relationships.values()))
