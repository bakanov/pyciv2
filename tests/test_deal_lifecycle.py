from dataclasses import replace
import unittest
from openciv3.deal_lifecycle import register_deal, expire_deals
from openciv3.diplomacy import INITIAL_PEACE
from openciv3.recurring_deals import RecurringDeal, DealType as T, DealKind as K, DealDirection as D
from openciv3.player_economy import player_commerce
import test_deal_payments
import test_turn_controller


class DealLifecycleTests(unittest.TestCase):
    def test_registration_and_paired_expiry(self):
        game, player, other = test_deal_payments.DealPaymentTests().fixture()
        left, right = player.civilization, other.civilization
        deal = RecurringDeal(T.GOLD, K.GOLD_PER_TURN, D.OUTBOUND, gold=7, duration=2)
        register_deal(game, left, right, deal)
        self.assertIn(right, player.contacts)
        self.assertEqual(game.diplomacy.relationships[right, left].deals, [deal.counterpart()])
        game.turn = 1
        self.assertEqual(expire_deals(game, left), ())
        before = player_commerce(game, player).net_gold
        game.turn = 2
        self.assertEqual(expire_deals(game, right), (deal.counterpart(),))
        self.assertEqual(player_commerce(game, player).net_gold, before + 7)
        self.assertEqual(game.diplomacy.relationships[left, right].deals, [])
        self.assertEqual(expire_deals(game, left), ())

    def test_invalid_registration_is_atomic(self):
        game, player, other = test_deal_payments.DealPaymentTests().fixture()
        left, right = player.civilization, other.civilization
        deal = RecurringDeal(T.GOLD, K.GOLD_PER_TURN, D.OUTBOUND, gold=7)
        for bad in (replace(deal, start=10), replace(deal, duration=0), replace(deal, against=left)):
            with self.assertRaises(ValueError):
                register_deal(game, left, right, bad)
        self.assertTrue(all(not r.deals for r in game.diplomacy.relationships.values()))
        game.diplomacy.relationships[left, right].at_war = True
        with self.assertRaises(ValueError):
            register_deal(game, left, right, deal)

    def test_turn_controller_expires_before_presenting_human_turn(self):
        game, controller = test_turn_controller.TurnControllerTests().fixture()
        left = game.human_player
        right = next(p.civilization for p in game.players if p.included and not p.barbarian and p.civilization != left)
        # Fixture may start at war; agreements require an explicit peace state.
        for pair in ((left, right), (right, left)):
            if pair in game.diplomacy.relationships:
                game.diplomacy.relationships[pair].at_war = False
        deal = RecurringDeal(T.GOLD, K.GOLD_PER_TURN, D.INBOUND, gold=3, duration=1)
        prior = {pair: list(game.diplomacy.relationships[pair].deals)
                 for pair in ((left, right), (right, left)) if pair in game.diplomacy.relationships}
        register_deal(game, left, right, deal)
        game.turn = 1
        before_rng = controller.rng.getstate()
        self.assertEqual(controller.advance().owner, left)
        for pair in ((left, right), (right, left)):
            self.assertEqual(game.diplomacy.relationships[pair].deals, prior.get(pair, [INITIAL_PEACE]))
        self.assertEqual(controller.rng.getstate(), before_rng)

    def test_passage_grants_remain_until_last_agreement_expires(self):
        game, player, other = test_deal_payments.DealPaymentTests().fixture()
        left, right = player.civilization, other.civilization
        first = RecurringDeal(T.DIPLOMATIC_AGREEMENT, K.RIGHT_OF_PASSAGE, D.EXCHANGE, duration=2)
        register_deal(game, left, right, first)
        register_deal(game, left, right, replace(first, duration=4))
        self.assertIn(right, game.diplomacy.passage_grants(left))
        self.assertIn(left, game.diplomacy.passage_grants(right))
        game.turn = 2
        expire_deals(game, left)
        self.assertIn(right, game.diplomacy.passage_grants(left))
        game.turn = 4
        expire_deals(game, right)
        self.assertNotIn(right, game.diplomacy.passage_grants(left))
        self.assertNotIn(left, game.diplomacy.passage_grants(right))

    def test_peace_and_protection_update_both_relationships(self):
        game, player, other = test_deal_payments.DealPaymentTests().fixture()
        left, right = player.civilization, other.civilization
        for pair in ((left, right), (right, left)):
            game.diplomacy.relationships[pair].at_war = True
            game.diplomacy.relationships[pair].refuse_contact_until_turn = 99
        peace = RecurringDeal(T.DIPLOMATIC_AGREEMENT, K.PEACE, D.EXCHANGE)
        register_deal(game, left, right, peace)
        for pair in ((left, right), (right, left)):
            self.assertFalse(game.diplomacy.at_war(*pair))
            self.assertEqual(game.diplomacy.relationships[pair].refuse_contact_until_turn, -1)
        protection = RecurringDeal(T.DIPLOMATIC_AGREEMENT, K.MUTUAL_PROTECTION, D.EXCHANGE)
        register_deal(game, left, right, protection)
        game.turn = 100
        self.assertEqual(expire_deals(game, left), ())
        self.assertTrue(game.diplomacy.relationships[left, right].mutual_protection)
        self.assertTrue(game.diplomacy.relationships[right, left].mutual_protection)

    def test_one_way_treaty_rejected_before_contact_or_mutation(self):
        game, player, other = test_deal_payments.DealPaymentTests().fixture()
        player.contacts.clear()
        treaty = RecurringDeal(T.DIPLOMATIC_AGREEMENT, K.RIGHT_OF_PASSAGE, D.OUTBOUND)
        with self.assertRaises(ValueError):
            register_deal(game, player.civilization, other.civilization, treaty)
        self.assertEqual(player.contacts, set())
        self.assertFalse(game.diplomacy.relationships[player.civilization, other.civilization].right_of_passage)
