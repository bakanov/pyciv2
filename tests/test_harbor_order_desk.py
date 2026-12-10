"""Player orders, fills, and notices through the same JSON requests as the Godot market desk."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from civ3_console.reference_host import ReferenceHost
from harbor_shop_play import BOARD, accept_row, advisor, charter_market, select
from openciv3.harbor_order_book import cancel_listing, listing_choices, post_listing
from openciv3.harbor_trade import HarborMarket
from openciv3.production_eligibility import can_train
from test_merchant_coast import next_turn


def request(host, page='orders', **options):
    return json.loads(host.request('advisor_interface', ['harbor-exchange', json.dumps(dict(page=page, **options))]))


def order_option(view, side, good, city=None, quantity=1):
    return next(row for row in view['choices'] if row['side'] == side and row['good'] == good
                and row['quantity'] == quantity and (city is None or row['city'] == city))


def place(host, venue, row, price):
    return request(host, venue=venue, order_action='place', side=row['side'], city=row['city'],
                   resource=row['resource'], quantity=row['quantity'], price=price)


def badge(host):
    return json.loads(host.request('snapshot', [])[3])['harbor_advice']


class StandingOrderDeskTests(unittest.TestCase):
    def setUp(self):
        self.host = ReferenceHost()
        self.host.experimental_ai = self.host.harbor_trade = True
        self.host.request('load', [str(BOARD)])
        self.session = self.host.session
        self.game = self.session.game
        self.city = next(c for c in self.game.cities if c.name == 'Ostia')
        charter_market(self.game, self.city)
        self.venue, self.owner = self.city.id, self.city.owner
        request(self.host, 'advice', mark_read=True)

    def sell_wines(self):
        v = advisor(self.session, city=self.venue, venue=self.venue)
        return accept_row(self.session, v, select(v, 'sell_rows', good='Wines', kind='vendor_sale'))

    def supplier_ask(self, resource, quantity=1):
        china = next(c for c in self.game.cities if c.name == 'Luoyang')
        m = HarborMarket(self.game)
        lot = next(c for c in listing_choices(m, china.owner, self.venue, 'ask')
                   if (c.resource, c.quantity) == (resource, quantity))
        post_listing(m, china.owner, self.venue, 'ask', china.id, resource, quantity, lot.suggested_limit)

    def lend(self, customer):
        desk = request(self.host, 'credit')
        row = next(r for r in desk['rows'] if r['action'] == 'Fund market loan' and f'to {customer} at Ostia' in r['label'])
        self.assertIn('credited', request(self.host, 'credit', accept=row['id'])['notice'])

    def test_place_cancel_filter_duplicate_and_other_venue_through_player_requests(self):
        charter_market(self.game, next(c for c in self.game.cities if c.name == 'Luoyang'))
        host, venue = self.host, self.venue
        v = request(host, venue=venue)
        self.assertNotIn('error', v)
        self.assertEqual(v['venue'], venue)
        self.assertTrue(next(x for x in v['venues'] if x['id'] == venue)['owned'])
        self.assertTrue(v['can_post'])
        iron = order_option(v, 'buy', 'Iron', self.city.id)
        self.assertGreater(iron['suggested_price'], 0)
        self.assertIn('error', place(host, venue, iron, 26))
        national = self.game.players[self.owner].gold
        wallet = self.sell_wines()['balance']
        for invalid_venue in (venue + 0.5, False):
            self.assertIn('error', place(host, invalid_venue, iron, 26))
        self.assertEqual(request(host, venue=venue)['available'], wallet)
        posted = place(host, venue, iron, 26)
        self.assertNotIn('error', posted)
        self.assertEqual((posted['balance'], posted['available']), (wallet, wallet - 26))
        mine = [x for x in posted['rows'] if x['mine'] and x['cancellable']]
        self.assertEqual(len(mine), 1)
        self.assertIn('Iron', mine[0]['label'] + mine[0]['detail'])
        order_id = mine[0]['id']
        self.assertIn('error', place(host, venue, iron, 26))
        foreign = next(x['id'] for x in posted['venues'] if not x['owned'])
        remote = request(host, venue=foreign)
        self.assertFalse(any(x['id'] == order_id and x['mine'] for x in remote['rows']))
        self.assertIn('error', request(host, venue=foreign, order_action='cancel', order_id=order_id))
        self.assertEqual(request(host, venue=venue)['available'], wallet - 26)
        canceled = request(host, venue=venue, order_action='cancel', order_id=order_id)
        self.assertNotIn('error', canceled)
        self.assertEqual(canceled['available'], wallet)
        history = request(host, 'advice')['rows']
        self.assertTrue({'posted', 'cancelled'} <= {r['kind'] for r in history})
        self.assertFalse(any(r['unread'] for r in history))
        self.assertEqual(badge(host)['unread'], 0)
        self.assertIn('error', request(host, venue=venue, order_action='cancel', order_id=order_id))
        self.assertEqual(self.game.players[self.owner].gold, national)

    def test_roman_wine_ask_reserves_only_the_spare_and_cancel_restores_the_shop(self):
        host, venue = self.host, self.venue
        v = request(host, venue=venue)
        wine = order_option(v, 'sell', 'Wines', self.city.id)
        posted = place(host, venue, wine, 90)
        self.assertNotIn('error', posted)
        self.assertEqual(posted['balance'], 0)  # Posting at a domestic market is free.
        order_id = next(x['id'] for x in posted['rows'] if x['mine'])
        shop = advisor(self.session, venue=venue)
        self.assertFalse(any(x['enabled'] and x['good'] == 'Wines' for x in shop['sell_rows']))
        self.assertIn('error', place(host, venue, wine, 90))
        self.assertNotIn('error', request(host, venue=venue, order_action='cancel', order_id=order_id))
        self.assertTrue(select(advisor(self.session, venue=venue), 'sell_rows',
                               good='Wines', kind='vendor_sale')['enabled'])

    def test_human_resource_bid_matches_foreign_supplier_and_news_persists_in_saved_game(self):
        self.sell_wines()
        v = request(self.host, venue=self.venue)
        iron = order_option(v, 'buy', 'Iron', self.venue)
        self.supplier_ask(iron['resource'])
        posted = place(self.host, self.venue, iron, 33)
        self.assertNotIn('error', posted)
        order_id = next(r['id'] for r in posted['rows'] if r['mine'])
        pending = request(self.host, venue=self.venue)
        self.assertEqual(pending['available'], posted['balance'] - 33)
        self.assertFalse(can_train(self.game, self.city, self.city.producing_unit))
        next_turn(self.session)
        after = request(self.host, venue=self.venue)
        self.assertFalse(any(r['id'] == order_id and r['mine'] for r in after['rows']))
        leases = [lease for lease in self.game.harbor_trade.leases if lease.cargo.buyer == self.owner
                  and lease.cargo.resource == iron['resource']]
        self.assertEqual(len(leases), 1)
        self.assertIsNotNone(leases[0].cargo.seller)  # A genuine civilization supplied the order.
        city = self.game.cities[self.venue]
        self.assertTrue(can_train(self.game, city, city.producing_unit))
        self.assertGreater(city.shields_stored, 12)
        self.assertFalse(self.game.autopilot_mode)
        self.assertIsNotNone(self.session.controller.human_turn)
        notice = badge(self.host)
        self.assertGreater(notice['unread'], 0)
        self.assertTrue(notice['summary'])
        messages = request(self.host, 'advice')['rows']
        self.assertTrue(any('iron' in (r['label'] + r['detail']).lower() for r in messages))
        self.assertTrue(any(r['turn'] == self.game.turn and r['venue'] == self.venue for r in messages))
        with TemporaryDirectory() as path:
            filename = str(Path(path) / 'standing-fill.c7py')
            self.host.request('save', [filename])
            self.host.request('load', [filename])
            self.assertEqual(badge(self.host)['unread'], notice['unread'])
            marked = request(self.host, 'advice', mark_read=True)
            self.assertEqual([r['id'] for r in marked['rows']], [r['id'] for r in messages])
            self.assertEqual(badge(self.host)['unread'], 0)
            self.host.request('save', [filename])
            self.host.request('load', [filename])
            self.assertEqual(badge(self.host)['unread'], 0)
            self.assertTrue(request(self.host, 'advice')['rows'])
            saved_book = self.host.session.game.harbor_trade
            self.assertEqual(next(c for c in saved_book.leases if c.cargo == leases[0].cargo).commission.rate, 1)
            hosting_before = dict(saved_book.commission_turns)
            first_fill = next(e for e in saved_book.market_events if e.kind == 'filled' and
                              e.market == self.venue and 'Iron' in e.message)
            next_turn(self.host.session)
            resumed = self.host.session.game.harbor_trade
            self.assertTrue(all(resumed.commission_turns.get(k) == v for k, v in hosting_before.items()))
            self.assertEqual([e for e in resumed.market_events if e.kind == 'filled' and
                              e.market == self.venue and e.message == first_fill.message], [first_fill])


    def test_food_bid_is_delivered_from_an_inland_ai_farm_on_the_actual_harvest(self):
        self.sell_wines()
        self.supplier_ask(None, quantity=3)
        v = request(self.host, venue=self.venue)
        food = order_option(v, 'buy', 'Food', self.venue, quantity=3)
        submitted = place(self.host, self.venue, food, 18)
        self.assertNotIn('error', submitted)
        initial = self.game.harbor_trade.wallets[self.owner, self.venue].purchase_gold
        self.assertEqual(self.game.cities[self.venue].size, 4)
        next_turn(self.session)
        book = self.game.harbor_trade
        self.assertEqual(self.game.cities[self.venue].size, 5)
        self.assertEqual(book.food_delta(self.venue, self.owner, self.game.turn), 3)
        self.assertEqual(book.held(self.owner, self.venue), 0)
        self.assertGreater(book.wallets[self.owner, self.venue].purchase_gold, initial)
        self.assertLessEqual(book.wallets[self.owner, self.venue].purchase_gold - initial, 18)
        farm = next(c for c in self.game.cities if c.name == 'Luoyang')
        self.assertEqual(book.food_delta(farm.id, farm.owner, self.game.turn), -3)
        self.assertTrue(any(x.kind == 'filled' and self.owner in x.recipients for x in book.market_events))
        self.assertTrue(any(c.cargo.destination == self.venue for c in book.food_agreements))

    def test_human_sale_pays_a_recurring_treasury_commission_from_the_foreign_buyer(self):
        self.lend('China')
        china = next(c for c in self.game.cities if c.name == 'Luoyang')
        v = request(self.host, venue=self.venue)
        wine = order_option(v, 'sell', 'Wines', self.venue)
        posted = place(self.host, self.venue, wine, 30)
        self.assertNotIn('error', posted)
        post_listing(HarborMarket(self.game), china.owner, self.venue, 'bid', china.id, wine['resource'], 1, 50)
        next_turn(self.session)
        book = self.game.harbor_trade
        filled = [l.cargo for l in book.leases if l.cargo.seller == self.owner
                  and l.cargo.resource == wine['resource']]
        self.assertEqual(len(filled), 1)
        self.assertEqual(filled[0].buyer, china.owner)
        self.assertEqual(book.wallets[self.owner, self.venue].sales_gold, 30)
        self.assertEqual(next(c for c in book.leases if c.cargo == filled[0]).commission.sold_rate, 0)
        self.assertFalse(any(o.owner == self.owner and o.resource == wine['resource'] for o in book.listings))
        next_turn(self.session)
        book = self.session.game.harbor_trade
        contract = next(c for c in book.leases if c.cargo == filled[0]).commission
        self.assertEqual(contract.paid_turns, 2)
        summary = request(self.host, venue=self.venue)
        paid = book.commission_turns[self.venue, self.owner, self.session.game.turn]
        self.assertGreaterEqual(paid, contract.bought_rate)
        self.assertEqual(float(summary['commission_collected']), paid / 4)

    def test_foreign_visitors_use_the_designated_exchange_and_pay_from_their_accounts(self):
        self.lend('Carthage')
        next_turn(self.session)
        board = request(self.host, venue=self.venue)
        visitors = [r for r in board['rows'] if r['kind'] == 'listing' and not r['mine']]
        self.assertGreaterEqual(len({r['trader'] for r in visitors}), 2)
        self.assertEqual({r['side'] for r in visitors}, {'buy', 'sell'})
        self.assertTrue(all(not r['cancellable'] for r in visitors))
        self.assertIn('error', request(self.host, venue=self.venue, order_action='cancel',
                                       order_id=visitors[0]['id']))
        first = request(self.host, 'advice', mark_read=True)['rows']
        self.assertTrue(any(r['kind'] == 'posted' and r['venue'] == self.venue for r in first))
        self.assertEqual(badge(self.host)['unread'], 0)
        next_turn(self.session)
        board = request(self.host, venue=self.venue)
        book = self.session.game.harbor_trade
        events = [e for e in book.market_events if e.kind == 'hosting_fee'
                  and e.market == self.venue and e.turn == self.session.game.turn]
        self.assertGreater(board['hosting_collected'], 0)
        self.assertEqual(sum(e.amount for e in events), board['hosting_collected'])
        self.assertTrue(all(e.payer != self.owner and self.owner in e.recipients for e in events))
        for owner in {e.payer for e in events}:
            self.assertGreaterEqual(book.wallets[owner, self.venue].hosting_paid,
                                    sum(e.amount for e in events if e.payer == owner))
        self.assertGreater(board['balance'], 0)
        self.assertEqual(board['available'], 0)  # Host fees alone do not open the personal trading account.
        history = request(self.host, 'advice')['rows']
        self.assertTrue(any(r['kind'] == 'hosting_fee' for r in history))
        self.assertTrue(all(not r['unread'] for r in history if r['kind'] == 'hosting_fee'))
        # The automatic buyer's limit falls short of the delivered peer ask.
        # Raise it enough to exercise settlement of the two visitors' orders.
        iron = next(i for i, good in enumerate(self.game.scenario.rules.resources) if good.name == 'Iron')
        market = HarborMarket(self.game)
        carthage = next(city for city in self.game.cities if city.name == 'Carthage')
        bid = next(row for row in book.listings if row.owner == carthage.owner and row.resource == iron and row.side == 'bid')
        cancel_listing(market, carthage.owner, bid.id)
        post_listing(market, carthage.owner, self.venue, 'bid', carthage.id, iron, 1, 41)
        next_turn(self.session)
        foreign_fills = [c for c in book.leases if c.cargo.market == self.venue
                         and c.cargo.seller is not None and self.owner not in (c.cargo.seller, c.cargo.buyer)]
        self.assertTrue(foreign_fills)
        lease = next(c for c in foreign_fills if c.cargo.resource == iron)
        self.assertEqual(self.game.scenario.civilizations[lease.cargo.seller].name, 'China')
        self.assertEqual(self.game.scenario.civilizations[lease.cargo.buyer].name, 'Carthage')
        self.assertEqual(lease.commission.rate, 2)
        next_turn(self.session)
        recurring = next(c for c in self.game.harbor_trade.leases if c.cargo == lease.cargo)
        self.assertEqual(recurring.commission.paid_turns, 2)


    def test_foreign_orders_can_be_seen_at_their_market_without_leaking_into_romes_advice(self):
        from openciv3.harbor_order_book import post_listing
        from openciv3.harbor_trade import HarborMarket
        china = next(c for c in self.game.cities if c.name == 'Luoyang')
        iron = next(i for i, good in enumerate(self.game.scenario.rules.resources) if good.name == 'Iron')
        # China posts on its own board. Rome is neither host nor counterparty.
        charter_market(self.game, china)
        order = post_listing(HarborMarket(self.game), china.owner, china.id, 'ask', china.id, iron, 1, 24)
        foreign = request(self.host, venue=china.id)
        public = next(r for r in foreign['rows'] if r['id'] == order.id)
        self.assertFalse(public['mine'])
        self.assertFalse(public['cancellable'])
        self.assertEqual(badge(self.host)['unread'], 0)
        self.assertFalse(any(row['kind'] == 'posted' for row in request(self.host, 'advice')['rows']))
        self.assertIn('error', request(self.host, venue=china.id, order_action='cancel', order_id=order.id))

    def test_operator_authorizes_a_wholesale_fill_in_the_order_book_and_resumes_it_after_save(self):
        china = next(c for c in self.game.cities if c.name == 'Luoyang')
        carthage = next(c for c in self.game.cities if c.name == 'Carthage')
        charter_market(self.game, china)
        foreign = advisor(self.session, city=self.venue, venue=china.id)
        accept_row(self.session, foreign, select(foreign, 'sell_rows', good='Wines', kind='vendor_sale'))
        self.lend('Carthage')
        self.assertIn('Deposited', request(self.host, 'credit', venue=china.id, deposit_gold=10)['notice'])
        m = HarborMarket(self.game)
        iron = next(i for i, good in enumerate(self.game.scenario.rules.resources) if good.name == 'Iron')
        bid = post_listing(m, carthage.owner, self.venue, 'bid', carthage.id, iron, 1, 50)
        board = request(self.host, venue=self.venue)
        self.assertTrue(next(row for row in board['rows'] if row['id'] == bid.id)['fillable'])
        confirmation = request(self.host, venue=self.venue, order_action='fill', order_id=bid.id)
        self.assertIn('next harvest', confirmation['notice'])
        self.assertFalse(m.book.warehouse)
        self.assertFalse(m.book.leases)
        with TemporaryDirectory() as temp:
            path = str(Path(temp) / 'approved-resale.c7py')
            self.host.request('save', [path])
            self.host.request('load', [path])
            next_turn(self.host.session)
        book = self.host.session.game.harbor_trade
        lot = next(lot for lot in book.warehouse if lot.cargo.resource == iron)
        match = next(lease for lease in book.leases if lease.cargo.warehouse == lot.id)
        self.assertEqual((lot.cargo.market, match.cargo.market, match.cargo.buyer),
                         (china.id, self.venue, carthage.owner))
        self.assertGreater(book.accounts[self.venue, self.owner].resale_margin, 0)

    def test_readonly_and_malformed_requests_do_not_post_or_drain_the_wallet(self):
        self.sell_wines()
        v = request(self.host, venue=self.venue)
        iron = order_option(v, 'buy', 'Iron', self.venue)
        before = (v['balance'], v['available'], tuple(self.game.harbor_trade.listings))
        for args in ({'side': 'invalid'}, {'price': -2}, {'price': 'two'}, {'resource': 9999},
                     {'city': next(c.id for c in self.game.cities if c.owner != self.owner)},
                     {'quantity': 0}, {'venue': 9000}):
            payload = dict(venue=self.venue, order_action='place', side=iron['side'], city=iron['city'],
                           resource=iron['resource'], quantity=1, price=27)
            payload.update(args)
            with self.subTest(args=args):
                self.assertIn('error', request(self.host, **payload))
        self.game.game_over = True
        self.assertIn('error', place(self.host, self.venue, iron, 26))
        self.game.game_over = False
        after = request(self.host, venue=self.venue)
        self.assertEqual((after['balance'], after['available'], tuple(self.game.harbor_trade.listings)), before)


if __name__ == '__main__':
    unittest.main()
