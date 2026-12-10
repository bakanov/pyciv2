from dataclasses import replace
from random import Random
import unittest
from unittest.mock import patch

from openciv3.cities import CityBuilding
from openciv3.city_economy import CityFood
from openciv3.diplomacy_loans import settle_loans
from openciv3.harbor_credit import draw_market_credit, market_credit_options
from openciv3.harbor_order_book import _pair, clear_listings, listing_choices, post_listing
from openciv3.harbor_trade import HarborMarket, clear_harbor_markets
from openciv3.harbor_trade_state import Cargo
from openciv3.harbor_warehouse import buy_stock, procure_options
from openciv3.savegame import dumps, loads
from openciv3.trade_calculator import AGREEMENT_TURNS, SellingCosts, automatic_commission, quote_cargo
from openciv3.trade_network import TradeNetwork
from openciv3.turn_controller import HumanTurn, TurnController

from harbor_shop_play import charter_market
from test_harbor_trade import city_chart


class MarketAgreementTests(unittest.TestCase):
    def setUp(self):
        self.game = city_chart()
        self.buyer, self.seller, self.host = self.game.cities
        self.book = self.game.harbor_trade
        self.seller.buildings.append(CityBuilding(0, self.seller.owner))

    def ask(self, site=None):
        venue = self.host if site is None else site
        market = HarborMarket(self.game)
        lot = next(c for c in listing_choices(market, self.seller.owner, venue.id, 'ask') if c.resource == 0)
        return post_listing(market, self.seller.owner, venue.id, 'ask', self.seller.id, 0, 1, lot.suggested_limit)

    def bid(self, cap=50, site=None):
        venue = self.host if site is None else site
        return post_listing(HarborMarket(self.game), self.buyer.owner, venue.id, 'bid', self.buyer.id, 0, 1, cap)

    def harvest(self):
        self.game.turn += 1
        with patch('openciv3.harbor_order_book._visits'):
            clear_harbor_markets(self.game)
        self.game.validate()

    def test_seller_and_buyer_costs_are_separate_and_have_a_price_floor(self):
        seller = SellingCosts(freight=4, handling=1, corruption=20, listing_fee=2, commission_rate=1)
        floor = seller.floor(13, AGREEMENT_TURNS)
        self.assertIsNone(quote_cargo(20, 45, seller, 3, 1, seller_floor=13, ask=floor - 1))
        p = quote_cargo(20, 45, seller, 3, 1, seller_floor=13, ask=floor + 1)
        self.assertEqual(p.seller_gold, p.seller_price - 4 - 1 - p.corruption - 2 - 5)
        self.assertEqual(p.buyer_cost, p.seller_price + 3 + 5)
        self.assertGreater(p.seller_gain, 0)
        self.assertGreater(p.buyer_gain, 0)
        self.assertLess(SellingCosts(freight=4, handling=1).floor(13, 20), floor)
        self.assertEqual([automatic_commission(gold, 1, -3) for gold in (100, 18, 1)], [1, 2, 3])

    def test_local_first_then_larger_market_for_bids_and_offers(self):
        charter_market(self.game, self.buyer)
        charter_market(self.game, self.seller)
        self.buyer.residents.pop()
        self.seller.residents.pop()
        ask, bid = self.ask(self.seller), self.bid(site=self.buyer)
        self.assertEqual({r.market for r in self.book.listings}, {self.seller.id, self.buyer.id})
        for _ in range(4):
            self.harvest()
            self.assertEqual({r.id for r in self.book.listings}, {ask.id, bid.id})
        self.harvest()
        self.assertFalse(self.book.leases)
        self.assertEqual({(r.market, r.side, r.created) for r in self.book.listings},
                         {(self.host.id, 'ask', 5), (self.host.id, 'bid', 5)})
        self.assertEqual(self.book.held(self.buyer.owner, self.buyer.id), 0)
        self.assertEqual(self.book.held(self.buyer.owner, self.host.id), bid.limit + 1)
        self.harvest()
        self.assertEqual(self.book.leases[0].cargo.market, self.host.id)
        self.assertEqual(self.book.leases[0].expires - self.game.turn, AGREEMENT_TURNS)

    def test_ai_without_a_market_lists_a_real_surplus_at_the_chartered_venue(self):
        self.seller.buildings.clear()
        self.game.turn += 1
        clear_listings(HarborMarket(self.game, during_round=True))
        ask = next(r for r in self.book.listings if r.owner == self.seller.owner and r.resource == 0 and r.side == 'ask')
        self.assertEqual(ask.market, self.host.id)
        self.assertEqual(ask.created, 1)
        self.assertFalse(ask.seek_hub)

    def test_resource_commissions_are_locked_and_only_treasury_receives_the_twenty_payments(self):
        ask = self.ask()
        bid = self.bid()
        terms = _pair(HarborMarket(self.game), ask, bid).price
        capital = self.game.players[self.host.owner]
        cash = capital.gold
        operator_wallet = self.book.balance(self.host.owner, self.host.id)
        self.harvest()
        self.assertEqual(self.book.leases[0].commission.rate, 2)
        self.assertEqual(self.book.balance(self.host.owner, self.host.id), operator_wallet + 2)
        self.assertEqual(self.book.treasury_commissions[self.host.owner], 2)
        self.assertEqual(self.book.balance(self.seller.owner, self.host.id) - 150, terms.seller_gold)
        self.assertEqual(capital.gold, cash)
        capital.gold = 0
        for _ in range(19):
            self.harvest()
        self.assertEqual(self.book.treasury_commissions[self.host.owner], 40)
        self.assertEqual(capital.gold, 10)
        self.assertEqual(TradeNetwork(self.game).resources_available(self.buyer), {0: 1})
        self.harvest()
        self.assertEqual(TradeNetwork(self.game).resources_available(self.buyer), {})
        self.assertEqual(capital.gold, 10)
        self.assertEqual(sum(v for (market, owner, _), v in self.book.commission_turns.items()
                             if (market, owner) == (self.host.id, self.host.owner)), 40)

    def test_cash_shortage_prices_out_an_order_and_early_break_refunds_unearned_escrow(self):
        ask = self.ask()
        self.bid(cap=ask.limit + 8)
        self.game.players[self.host.owner].gold = 0
        self.harvest()
        self.assertFalse(self.book.leases)
        self.assertEqual(len(self.book.listings), 2)
        self.game.players[self.host.owner].gold = 150
        self.harvest()
        self.assertEqual(len(self.book.leases), 1)
        old_balance = self.book.balance(self.buyer.owner, self.host.id)
        self.host.buildings.clear()
        self.harvest()
        self.assertFalse(self.book.leases)
        self.assertEqual(self.book.wallets[self.buyer.owner, self.host.id].refund_quarters, 19)
        self.assertEqual(self.book.balance(self.buyer.owner, self.host.id), old_balance + 4)

    def test_charter_holders_trade_at_home_without_freight_or_commission(self):
        charter_market(self.game, self.buyer)
        charter_market(self.game, self.seller)
        market = HarborMarket(self.game)
        at_home = next(q for q in market.options(self.buyer, 0, 100, venue=self.buyer.id)
                       if q.cargo.seller == self.seller.owner)
        self.assertEqual((at_home.price.freight, at_home.price.buyer_commission), (0, 0))
        local_export = next(q for q in market.options(self.buyer, 0, 100, venue=self.seller.id)
                            if q.cargo.seller == self.seller.owner)
        self.assertEqual(local_export.price.seller_gold, local_export.price.seller_price)
        self.assertEqual((local_export.price.seller_rate, local_export.price.corruption,
                          local_export.price.seller_freight, local_export.price.market_fee), (0, 0, 0, 0))

    def test_buyer_freight_stops_at_the_first_owned_road_tile(self):
        self.game.ownership[10, 12] = self.buyer.id
        m = HarborMarket(self.game)
        c = Cargo(self.buyer.owner, self.buyer.id, self.host.id, self.host.owner, self.seller.owner,
                  (self.seller.x, self.seller.y), None, 0, 1)
        inbound, full, billable = m.legs(c)
        self.assertEqual((full.roads, billable.roads), (2, 1))
        q = m.evaluate(c, 100)
        self.assertEqual(q.price.seller_freight, inbound.gold)
        self.assertEqual(q.price.freight, billable.gold)

    def test_loan_opens_only_the_named_market_and_repayment_stays_in_treasury(self):
        self.book.wallets.clear()
        m = HarborMarket(self.game)
        borrower, lender = self.buyer.owner, self.host.owner
        cash = [p.gold for p in self.game.players]
        with patch.object(m, 'income', return_value=20):
            loan = market_credit_options(m, borrower)[0]
            draw_market_credit(m, loan)
        self.assertEqual(loan.venue, self.host.id)
        self.assertEqual(self.game.players[borrower].gold, cash[borrower])
        self.assertEqual(self.game.players[lender].gold, cash[lender] - loan.principal)
        self.assertEqual(self.book.available(borrower, self.host.id), loan.principal)
        with self.assertRaises(ValueError):
            self.book.pay(borrower, self.buyer.id, 1)
        self.game.turn = 1
        settle_loans(self.game)
        self.assertEqual(self.book.balance(borrower, self.host.id), loan.principal)
        self.assertLess(self.game.players[borrower].gold, cash[borrower])

    def test_merchant_fills_a_bid_using_a_real_wholesale_purchase_at_another_market(self):
        charter_market(self.game, self.seller)
        ask = self.ask(self.seller)
        self.bid(80)
        with patch('openciv3.harbor_order_book._ai_take', return_value=None):
            self.harvest()
        lot = self.book.warehouse[0]
        lease = self.book.leases[0]
        self.assertEqual((lot.cargo.market, lot.cargo.destination), (self.seller.id, self.host.id))
        self.assertEqual(lease.cargo.warehouse, lot.id)
        self.assertGreater(lot.price.freight, 0)
        self.assertEqual(self.book.balance(self.seller.owner, self.seller.id),
                         150 + lot.price.seller_gold)
        self.assertEqual(lot.price.seller_price, ask.limit)
        self.assertEqual(self.book.balance(self.host.owner, self.seller.id), 150 - lot.price.buyer_cost)
        self.assertGreater(self.book.balance(self.host.owner, self.host.id) - 150, lot.price.buyer_cost)
        self.assertGreater(self.book.accounts[self.host.id, self.host.owner].resale_margin, 0)
        self.assertEqual(TradeNetwork(self.game).resources_available(self.buyer), {0: 1})
        self.assertEqual(TradeNetwork(self.game).resources_available(self.seller), {0: 1})
        self.assertEqual(self.book.treasury_commissions[self.host.owner], 1)

    def test_stock_survives_reload_and_delays_the_full_resource_term_until_resale(self):
        charter_market(self.game, self.seller)
        m = HarborMarket(self.game)
        offer = next(o for o in procure_options(m, self.host.owner, self.host.id) if o.shipment.cargo.resource == 0)
        self.assertEqual(procure_options(m, self.buyer.owner, self.buyer.id), [])
        before = self.book.balance(self.host.owner, self.seller.id)
        lot = buy_stock(m, self.host.owner, self.host.id, offer)
        self.assertEqual(self.book.balance(self.host.owner, self.seller.id), before - offer.shipment.price.buyer_cost)
        self.assertEqual(TradeNetwork(self.game).resources_available(self.buyer), {})
        control = TurnController(self.game, Random(42))
        control._human_turn = HumanTurn(self.game.human_player, self.game.turn, False)
        saved = loads(dumps(control)).game
        self.assertEqual(saved.harbor_trade.warehouse, [lot])
        self.game = saved
        self.buyer, self.seller, self.host = saved.cities
        self.book = saved.harbor_trade
        self.harvest()
        self.bid(80)
        self.harvest()
        self.assertEqual(self.book.warehouse[0].sold_until, self.game.turn + AGREEMENT_TURNS)

    def test_food_agreement_delivers_and_pays_only_when_the_lot_can_ship(self):
        m = HarborMarket(self.game, during_round=True)
        self.buyer.food_stored = 0
        supply = CityFood(produced=12, consumed=6, surplus=6, food_box=20, turns=None)
        with patch.object(HarborMarket, 'food', return_value=supply):
            c = Cargo(self.buyer.owner, self.buyer.id, self.host.id, self.host.owner, self.seller.owner,
                      (self.seller.x, self.seller.y), self.seller.id, None, 2)
            q = m.evaluate(c, 30)
            self.assertIsNotNone(q)
            m.book.food_turn = self.game.turn
            m.settle(q, sign_food=True)
            self.assertEqual(self.book.food_agreements[0].expires, AGREEMENT_TURNS)
            self.harvest()
            self.assertEqual(self.book.food_delta(self.buyer.id, self.buyer.owner, self.game.turn), 2)
            self.assertEqual(self.book.food_delta(self.seller.id, self.seller.owner, self.game.turn), -2)
        old = self.book.treasury_commissions[self.host.owner]
        with patch.object(HarborMarket, 'food', return_value=replace(supply, surplus=0)):
            self.harvest()
        self.assertEqual(self.book.treasury_commissions[self.host.owner], old)
