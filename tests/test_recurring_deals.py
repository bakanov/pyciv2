from dataclasses import replace
import unittest
from openciv3.recurring_deals import RecurringDeal, DealType as T, DealKind as K, DealDirection as D, payments
from openciv3.save_codec import encode, decode


class RecurringDealTests(unittest.TestCase):
    def test_counterpart_preserves_start_and_payload(self):
        original = RecurringDeal(T.GOLD, K.GOLD_PER_TURN, D.OUTBOUND, gold=7, start=43, duration=20)
        mirror = original.counterpart()
        self.assertEqual(mirror.direction, D.INBOUND)
        self.assertEqual((mirror.gold, mirror.start, mirror.end), (7, 43, 63))
        self.assertEqual(mirror.counterpart(), original)
        resource = RecurringDeal(T.RESOURCE, K.RESOURCE_PER_TURN, D.INBOUND, resource='Iron', start=8)
        self.assertEqual(resource.counterpart().resource, 'Iron')
        self.assertEqual(resource.counterpart().start, 8)

    def test_expiry_boundary_and_exceptions(self):
        deal = RecurringDeal(T.GOLD, K.GOLD_PER_TURN, D.INBOUND, gold=3, start=10)
        self.assertEqual(deal.turns_remaining(29), 1)
        self.assertFalse(deal.expires(29))
        self.assertTrue(deal.expires(30))
        self.assertEqual(deal.turns_remaining(99), 0)
        self.assertFalse(deal.expires(99, at_war=True))
        self.assertFalse(deal.expires(99, locked_peace=True))
        for kind in (K.PEACE, K.MUTUAL_PROTECTION):
            treaty = RecurringDeal(T.DIPLOMATIC_AGREEMENT, kind, D.EXCHANGE, duration=0)
            self.assertFalse(treaty.expires(100))
            self.assertEqual(treaty.counterpart(), treaty)
        self.assertEqual(RecurringDeal(T.DIPLOMATIC_AGREEMENT, K.PEACE, D.EXCHANGE).end, 0)

    def test_accounting_and_codec_roundtrip(self):
        income = RecurringDeal(T.GOLD, K.GOLD_PER_TURN, D.INBOUND, gold=10)
        expense = replace(income, direction=D.OUTBOUND, gold=4)
        resource = RecurringDeal(T.LUXURY, K.LUXURY_PER_TURN, D.INBOUND, resource='Wine')
        result = payments((income, expense, resource))
        self.assertEqual((result.incoming, result.outgoing, result.net), (10, 4, 6))
        for deal in (income, expense, resource):
            self.assertEqual(decode(encode(deal), RecurringDeal), deal)

    def test_invalid_payment_shapes(self):
        base = RecurringDeal(T.GOLD, K.GOLD_PER_TURN, D.INBOUND)
        for change in ({'gold': -1}, {'duration': -1}, {'start': -1}, {'against': 0},
                       {'direction': D.EXCHANGE}, {'kind': K.RESOURCE_PER_TURN}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                replace(base, **change)
