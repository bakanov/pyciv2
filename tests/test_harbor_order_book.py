"""Settlement invariants for the public order book, using the real market and save codec."""

from dataclasses import replace
import json
import unittest

from harbor_shop_play import advisor, port_session, sell_surplus
from openciv3.harbor_order_book import _pair, cancel_listing, clear_listings, post_listing
from openciv3.harbor_trade import HarborMarket
from openciv3.savegame import dumps, loads
from openciv3.trade_network import TradeNetwork
from test_harbor_trade import city_chart


class StandingOrdersTests(unittest.TestCase):
    def setUp(self):
        self.game = city_chart(funded=False, home_market=True)
        self.desk = HarborMarket(self.game)
        self.book = self.desk.book
        self.buyer, self.seller, self.host = self.game.cities

    def bid(self, limit, *, venue=None, **options):
        market = self.buyer.id if venue is None else venue
        return post_listing(self.desk, self.buyer.owner, market, 'bid', self.buyer.id, 0, 1, limit, **options)

    def ask(self, limit, *, venue=None, **options):
        market = self.buyer.id if venue is None else venue
        return post_listing(self.desk, self.seller.owner, market, 'ask', self.seller.id, 0, 1, limit, **options)

    def harvest(self):
        self.game.turn += 1
        self.desk = HarborMarket(self.game, during_round=True)
        self.desk.refresh_leases()
        self.desk.advance_agreements()
        clear_listings(self.desk, ai_visits=False)

    def test_bid_reserves_only_personal_local_proceeds_and_releases_on_authorized_cancel(self):
        owner, venue = self.buyer.owner, self.buyer.id
        treasury = self.game.players[owner].gold
        self.book.sale(owner, self.host.id, 60)
        self.book.service_fee(owner, venue, 7)
        with self.assertRaises(ValueError):
            self.bid(25)
        self.assertEqual(self.book.listings, [])
        self.book.sale(owner, venue, 40)
        order = self.bid(31)
        self.assertEqual((self.book.balance(owner, venue), self.book.held(owner, venue),
                          self.book.available(owner, venue)), (47, 31, 16))
        self.assertEqual(self.book.available(owner, self.host.id), 60)
        with self.assertRaises(ValueError):
            self.bid(17)
        with self.assertRaises(ValueError):
            cancel_listing(self.desk, self.seller.owner, order.id)
        self.assertEqual(self.book.held(owner, venue), 31)
        cancel_listing(self.desk, owner, order.id)
        self.assertEqual(self.book.available(owner, venue), 47)
        self.assertEqual(self.game.players[owner].gold, treasury)
        self.assertFalse(self.book.listings)
        with self.assertRaises(ValueError):
            cancel_listing(self.desk, owner, order.id)

    def test_spare_deposit_cannot_back_two_asks_or_be_sold_to_visiting_merchants(self):
        def spot_bids():
            return [q for q in self.desk.vendor_bids(self.seller.owner)
                    if q.order.resource == 0]
        self.book.sale(self.seller.owner, self.buyer.id, 8)
        self.book.sale(self.seller.owner, self.host.id, 8)
        self.assertTrue(spot_bids())
        order = self.ask(24)
        self.assertFalse(spot_bids())
        with self.assertRaises(ValueError):
            self.ask(19, venue=self.host.id)
        # Posting alone grants no entitlement to any buyer.
        self.assertNotIn(0, TradeNetwork(self.game).resources_available(self.buyer))
        cancel_listing(self.desk, self.seller.owner, order.id)
        self.assertTrue(spot_bids())
        self.assertNotEqual(self.ask(31, venue=self.host.id).id, order.id)

    def test_crossed_orders_settle_once_and_credit_a_third_party_market(self):
        venue, host, buyer, seller = self.host.id, self.host.owner, self.buyer.owner, self.seller.owner
        self.book.sale(buyer, venue, 100)
        self.book.sale(seller, venue, 8)  # funds standby while the foreign ask is open
        reserves = [p.gold for p in self.game.players]
        bid = self.bid(65, venue=venue)
        ask = self.ask(31, venue=venue)
        quote = _pair(self.desk, ask, bid)
        self.harvest()
        self.assertFalse({bid.id, ask.id}.intersection(o.id for o in self.book.listings))
        self.assertEqual(self.book.held(buyer, venue), 0)
        receipt = self.book.wallets[seller, venue]
        paid = self.book.wallets[buyer, venue].purchase_gold
        fee = self.book.wallets[host, venue].fee_gold
        self.assertEqual(receipt.sales_gold - 8, quote.price.seller_gold)
        self.assertLessEqual(paid, bid.limit)
        self.assertGreater(fee, 0)
        self.assertGreaterEqual(paid, receipt.sales_gold - 8 + fee)
        self.assertEqual(self.book.wallets[buyer, venue].hosting_paid, 0)
        self.assertEqual(self.book.balance(buyer, venue), 100 - paid)
        self.assertEqual(self.book.balance(host, venue), fee)
        self.assertEqual(reserves, [p.gold for p in self.game.players])
        self.assertEqual(len([lease for lease in self.book.leases if lease.cargo.destination == self.buyer.id]), 1)
        self.assertEqual(TradeNetwork(self.game).resources_available(self.buyer).get(0), 1)
        self.assertEqual(TradeNetwork(self.game).resources_available(self.seller).get(0), 1)
        snapshot = [(key, w.balance, w.sales, w.purchases) for key, w in self.book.wallets.items()]
        clear_listings(self.desk, ai_visits=False)
        self.assertEqual([(key, w.balance, w.sales, w.purchases) for key, w in self.book.wallets.items()], snapshot)
        self.assertEqual(len(self.book.leases), 1)

    def test_host_collects_one_per_foreign_bid_and_two_per_foreign_ask_only_while_open(self):
        venue, host, buyer, seller = self.host.id, self.host.owner, self.buyer.owner, self.seller.owner
        self.book.sale(buyer, venue, 18)
        self.book.sale(seller, venue, 18)
        reserves = [p.gold for p in self.game.players]
        bid = self.bid(1, venue=venue, duration=4)
        ask = self.ask(150, venue=venue, duration=4)
        self.assertEqual(self.book.held(buyer, venue), 2)
        self.assertEqual(self.book.held(seller, venue), 0)
        self.harvest()
        self.assertEqual(self.book.hosting_income[venue, host, self.game.turn], 3)
        self.assertEqual(self.book.balance(host, venue), 3)
        self.assertEqual(self.book.balance(buyer, venue), 17)
        self.assertEqual(self.book.balance(seller, venue), 16)
        self.assertEqual(self.book.held(buyer, venue), 2)
        self.assertEqual(self.book.held(seller, venue), 0)
        cancel_listing(self.desk, seller, ask.id)
        self.harvest()
        self.assertEqual(self.book.hosting_income[venue, host, self.game.turn], 1)
        self.assertEqual(self.book.balance(host, venue), 4)
        cancel_listing(self.desk, buyer, bid.id)
        self.harvest()
        self.assertEqual(self.book.hosting_income.get((venue, host, self.game.turn), 0), 0)
        self.assertEqual(self.book.balance(host, venue), 4)
        self.assertEqual([p.gold for p in self.game.players], reserves)

    def test_same_destination_bids_at_two_markets_only_clear_one_iron_lease(self):
        # Three connected physical deposits back two distinct vendor asks plus a domestic copy.
        # The buyer can afford either bid, but the first shipment satisfies its second request.
        buyer, seller, host = self.buyer, self.seller, self.host
        self.game.ownership[14, 10] = seller.id
        self.game.world = replace(self.game.world, tiles=tuple(
            replace(t, resource=0) if (t.x, t.y) == (14, 10) else t for t in self.game.world.tiles))
        self.game.scenario.world = self.game.world
        self.desk = HarborMarket(self.game)
        bids = []
        for venue in (buyer.id, host.id):
            self.book.sale(buyer.owner, venue, 90)
            self.book.sale(seller.owner, venue, 20)
            self.ask(31, venue=venue)
            bids.append(self.bid(45, venue=venue))
        self.harvest()
        self.assertEqual(len([l for l in self.book.leases if l.cargo.buyer == buyer.owner]), 1)
        self.assertEqual(sum(w.purchases for (o, _), w in self.book.wallets.items() if o == buyer.owner), 1)
        self.assertFalse(set(o.id for o in bids).intersection(o.id for o in self.book.listings))
        self.assertEqual(self.book.held(buyer.owner, host.id), 0)
        self.assertEqual(self.book.wallets[buyer.owner, host.id].hosting_paid, 0)
        self.assertEqual(TradeNetwork(self.game).resources_available(buyer).get(0), 1)

    def test_redirected_sale_releases_only_the_lot_it_actually_fills(self):
        buyer, seller, host = self.buyer, self.seller, self.host
        self.book.sale(buyer.owner, buyer.id, 100)
        self.book.sale(seller.owner, host.id, 20)
        ask = self.ask(50, venue=host.id, automated=True)
        # This offer holds the farther of two deposits. The closer one has to
        # stay in the producer's network after the sale.
        ask = replace(ask, origin=(18, 10))
        self.book.listings[:] = [ask]
        bid = self.bid(60, automated=True)
        self.game.turn = bid.created + 1
        self.harvest()

        self.assertEqual([(lease.cargo.origin, lease.cargo.market) for lease in self.book.leases],
                         [(ask.origin, buyer.id)])
        self.assertFalse(self.book.listings)
        self.assertEqual(TradeNetwork(self.game).resources_available(seller).get(0), 1)

    def test_lowest_delivered_offer_wins_over_the_earlier_expensive_seller(self):
        buyer, farm, second = self.buyer, self.seller, self.host
        points = {(10, 14), (10, 12)}
        self.game.ownership.update({point: second.id for point in points})
        self.game.world = replace(self.game.world, tiles=tuple(
            replace(t, resource=0) if (t.x, t.y) in points else t for t in self.game.world.tiles))
        self.game.scenario.world = self.game.world
        self.desk = HarborMarket(self.game)
        for city in (buyer, farm, second):
            self.book.sale(city.owner, buyer.id, 90)
        older = self.ask(40)
        cheaper = post_listing(self.desk, second.owner, buyer.id, 'ask', second.id, 0, 1, 24)
        bid = self.bid(60)
        quote = _pair(self.desk, cheaper, bid)
        self.harvest()
        self.assertEqual([(l.cargo.seller, l.cargo.buyer) for l in self.book.leases],
                         [(second.owner, buyer.owner)])
        self.assertEqual(self.book.wallets[second.owner, buyer.id].sales_gold - 90, quote.price.seller_gold)
        self.assertIn(older.id, [o.id for o in self.book.listings])
        self.assertLess(self.book.wallets[buyer.owner, buyer.id].purchase_gold, older.limit)

    def test_prepaid_lease_survives_an_empty_local_wallet_and_never_charges_buyer_treasury(self):
        buyer, seller, host = self.buyer.owner, self.seller.owner, self.host.owner
        venue = self.host.id
        self.book.sale(buyer, venue, 90)
        self.book.sale(seller, venue, 10)
        self.bid(45, venue=venue)
        self.ask(31, venue=venue)
        self.harvest()
        self.assertEqual(self.book.leases[0].commission.paid_turns, 1)
        self.assertEqual(TradeNetwork(self.game).resources_available(self.buyer).get(0), 1)
        self.book.pay(buyer, venue, self.book.available(buyer, venue))
        national = self.game.players[buyer].gold
        host_balance = self.book.balance(host, venue)
        self.harvest()
        self.assertEqual(self.book.leases[0].commission.paid_turns, 2)
        self.assertEqual(TradeNetwork(self.game).resources_available(self.buyer).get(0), 1)
        self.assertEqual(self.book.balance(buyer, venue), 0)
        self.assertEqual(self.book.balance(host, venue), host_balance)
        self.assertEqual(self.game.players[buyer].gold, national)

    def test_two_foreign_parties_pay_their_commissions_for_twenty_active_turns(self):
        buyer, seller, host = self.buyer.owner, self.seller.owner, self.host.owner
        venue = self.host.id
        self.book.sale(buyer, venue, 90)
        self.book.sale(seller, venue, 10)
        self.bid(45, venue=venue)
        self.ask(31, venue=venue)
        self.harvest()
        contract = self.book.leases[0]
        start = contract.commission.start
        self.assertEqual(contract.expires - start, 20)
        while self.game.turn <= contract.expires:
            self.harvest()
        payments = {turn: revenue for (site, owner, turn), revenue in self.book.commission_turns.items()
                    if (site, owner) == (venue, host)}
        self.assertEqual(payments, {turn: 2 for turn in range(start, contract.expires)})
        self.assertEqual(self.book.wallets[buyer, venue].hosting_paid, 0)
        self.assertFalse(self.book.leases)

    def test_unmatched_low_bid_expires_without_charge_or_abstract_fill(self):
        owner, venue = self.buyer.owner, self.buyer.id
        self.book.sale(owner, venue, 35)
        order = self.bid(1, duration=2)
        self.harvest()
        self.assertEqual(self.book.held(owner, venue), 1)
        while self.game.turn <= order.expires:
            self.harvest()
        self.assertNotIn(order.id, [o.id for o in self.book.listings])
        self.assertEqual((self.book.available(owner, venue), self.book.balance(owner, venue)), (35, 35))
        self.assertFalse(self.book.leases)

    def test_unfunded_ask_remains_listed_without_generating_a_fee_receipt(self):
        venue, host, seller = self.host.id, self.host.owner, self.seller.owner
        self.book.sale(seller, venue, 2)
        ask = self.ask(150, venue=venue, duration=5)
        self.harvest()
        self.assertEqual(self.book.balance(seller, venue), 0)
        self.assertEqual(self.book.balance(host, venue), 2)
        self.harvest()
        self.assertIn(ask.id, [o.id for o in self.book.listings])
        self.assertEqual((self.book.balance(seller, venue), self.book.held(seller, venue)), (0, 0))
        self.assertEqual(self.book.balance(host, venue), 2)
        self.assertEqual(self.book.hosting_income.get((venue, host, self.game.turn), 0), 0)

    def test_closed_market_invalidates_its_orders_and_releases_the_hold(self):
        venue, buyer = self.host.id, self.buyer.owner
        self.book.sale(buyer, venue, 40)
        order = self.bid(32, venue=venue)
        self.host.buildings.clear()
        self.harvest()
        self.assertNotIn(order.id, [o.id for o in self.book.listings])
        self.assertEqual(self.book.available(buyer, venue), 40)
        self.assertFalse(self.book.leases)

    def test_foreign_city_invalid_venue_and_invalid_lot_parameters_have_no_effect(self):
        owner, venue = self.buyer.owner, self.buyer.id
        self.book.sale(owner, venue, 60)
        wrong = [
            (venue, 'bid', self.seller.id, 0, 1, 25),
            (self.seller.id, 'bid', self.buyer.id, 0, 1, 25),  # farm has no market
            (venue, 'bid', self.buyer.id, 0, 0, 25),
            (venue, 'bid', self.buyer.id, 0, 2, 25),  # strategic leases are one lot
            (venue, 'bid', self.buyer.id, 0, 1, -1),
            (venue, 'bid', self.buyer.id, 999, 1, 25),
            (venue, 'ask', self.buyer.id, 0, 1, 25),  # no iron deposit
            (venue, 'invalid', self.buyer.id, 0, 1, 25),
        ]
        for args in wrong:
            with self.subTest(args=args), self.assertRaises(ValueError):
                post_listing(self.desk, owner, *args)
        self.assertEqual(self.book.listings, [])
        self.assertEqual(self.book.available(owner, venue), 60)

    def test_saved_human_ask_keeps_its_spare_stock_reserved_without_affecting_another_game(self):
        session = port_session()
        game, owner = session.game, session.game.human_player
        venue = game.cities[0].id
        wines = next(i for i, good in enumerate(game.scenario.rules.resources) if good.name == 'Wines')
        ask = post_listing(HarborMarket(game), owner, venue, 'ask', venue, wines, 1, 30)
        controller = loads(dumps(session.controller))
        clone = HarborMarket(controller.game)
        self.assertEqual(clone.book.listings, [ask])
        self.assertFalse(any(q.order.resource == wines for q in clone.vendor_bids(owner)))
        cancel_listing(clone, owner, ask.id)
        self.assertTrue(any(q.order.resource == wines for q in clone.vendor_bids(owner)))
        self.assertFalse(any(q.order.resource == wines for q in HarborMarket(game).vendor_bids(owner)))

    def test_saved_bid_preserves_terms_and_its_hold_is_isolated_from_original_game(self):
        session = port_session()
        game, owner = session.game, session.game.human_player
        venue = game.cities[0].id
        iron = next(i for i, good in enumerate(game.scenario.rules.resources) if good.name == 'Iron')
        funded = sell_surplus(session, advisor(session, city=venue, venue=venue), 26)
        original = post_listing(HarborMarket(game), owner, venue, 'bid', venue, iron, 1, 26)
        encoded = dumps(session.controller)
        clone = loads(encoded).game
        self.assertEqual(clone.harbor_trade.listings, game.harbor_trade.listings)
        self.assertEqual(clone.harbor_trade.held(owner, venue), 26)
        cancel_listing(HarborMarket(clone), owner, original.id)
        self.assertFalse(clone.harbor_trade.listings)
        self.assertEqual(clone.harbor_trade.available(owner, venue), funded['balance'])
        self.assertEqual(game.harbor_trade.held(owner, venue), 26)
        self.assertEqual([o.id for o in game.harbor_trade.listings], [original.id])
        # A corrupt saved cap must not silently release money or create an unfunded bid.
        envelope = json.loads(encoded)
        records = envelope['snapshot']['fields']['game']['fields']['harbor_trade']['fields']['listings']
        records[0]['fields']['limit'] = funded['balance'] + 1  # valid price, insufficient backed proceeds
        with self.assertRaises(ValueError):
            loads(json.dumps(envelope).encode())


if __name__ == '__main__':
    unittest.main()
