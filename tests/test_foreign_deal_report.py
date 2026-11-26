import unittest
from openciv3.advisor_reports import foreign_deals_report
from openciv3.recurring_deals import RecurringDeal, DealType as T, DealKind as K, DealDirection as D
import test_deal_payments


class ForeignDealReportTests(unittest.TestCase):
    def test_direction_payload_filters_and_refresh(self):
        game, player, other = test_deal_payments.DealPaymentTests().fixture()
        owner, rival = player.civilization, other.civilization
        relation = game.diplomacy.relationships[owner, rival]
        relation.deals.extend((RecurringDeal(T.GOLD, K.GOLD_PER_TURN, D.INBOUND, gold=12),
                              RecurringDeal(T.LUXURY, K.LUXURY_PER_TURN, D.OUTBOUND, resource='Wine'),
                              RecurringDeal(T.DIPLOMATIC_AGREEMENT, K.PEACE, D.EXCHANGE)))
        player.contacts.clear()
        self.assertEqual(foreign_deals_report(game, owner), ())
        player.contacts.add(rival)
        rows = foreign_deals_report(game, owner)
        self.assertEqual([(r.direction, r.item) for r in rows], [('Inbound', '12 gold per turn'), ('Outbound', 'Wine')])
        other.defeated = True
        self.assertEqual(foreign_deals_report(game, owner), ())
        other.defeated = False
        relation.deals.clear()
        self.assertEqual(foreign_deals_report(game, owner), ())
        self.assertEqual(len(rows), 2)
