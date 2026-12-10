"""Authoritative shop actions and state through the JSON interface used by the game."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from civ3_console.harbor_exchange import exchange
from civ3_console.turn_notices import round_notices
from openciv3.harbor_trade import HarborMarket, clear_harbor_markets
from openciv3.production_eligibility import can_train
from openciv3.savegame import save, load, dumps, loads
from openciv3.treasury import TreasuryUpdate
from openciv3.turn_phases import PlayerRound
from civ3_console.session import ConsoleSession

from harbor_shop_play import accept_row, advisor, port_session, select, sell_surplus


class ExchangePlayerTests(unittest.TestCase):
    def setUp(self):
        self.session = port_session(foreign=('Luoyang',))
        self.game = self.session.game
        self.human = self.game.human_player
        self.city = next(c for c in self.game.cities if c.name == 'Ostia')
        self.view = advisor(self.session, city=self.city.id, venue=self.city.id)

    def test_sides_quotes_and_zero_local_wallet_despite_full_treasury(self):
        view = self.view
        self.assertEqual((view['venue'], view['city']), (self.city.id, self.city.id))
        self.assertIn('Ostia', view['venue_name'])
        self.assertEqual((view['balance'], view['available']), (0, 0))
        self.assertGreater(self.game.players[self.human].gold, 0)
        self.assertGreater(len(view['venues']), 1)
        self.assertEqual(len(view['venues']), len({v['id'] for v in view['venues']}))
        self.assertTrue(any(row['enabled'] for row in view['sell_rows']))
        self.assertTrue(view['buy_rows'])
        self.assertTrue(
            all(not row['enabled'] and row['reason'] for row in view['buy_rows'] if row['price'] > 0)
        )
        for side in ('sell_rows', 'buy_rows'):
            for row in view[side]:
                for field in ('label', 'detail', 'good', 'price', 'quantity', 'icon', 'kind', 'enabled'):
                    self.assertIn(field, row)
                self.assertGreaterEqual(row['price'], 0)
        self.assertGreaterEqual(len({r['good'] for r in view['buy_rows']}), 9)
        self.assertTrue({'Iron', 'Food', 'Horses'}.issubset({r['good'] for r in view['buy_rows']}))
        self.assertTrue(any(r['abstract'] for r in view['buy_rows']))
        self.assertTrue(any(not r['abstract'] for r in view['buy_rows']))

    def test_sales_stay_local_and_different_venue_rejects_token_even_with_ample_treasury(self):
        v = self.view
        offer = max(
            (r for r in v['sell_rows'] if r['kind'] == 'vendor_sale' and r['enabled']),
            key=lambda r: r['price'],
        )
        other_id = next(other['id'] for other in v['venues'] if other['id'] != v['venue'])
        before = self.game.players[self.human].gold
        wrong = advisor(self.session, city=v['city'], venue=other_id, accept=offer['action'])
        self.assertIn('error', wrong)
        v = accept_row(self.session, v, offer)
        self.assertEqual(v['balance'], offer['price'])
        self.assertEqual(v['available'], v['balance'])
        self.assertEqual(self.game.players[self.human].gold, before)
        wrong = advisor(self.session, city=v['city'], venue=other_id)
        self.assertEqual(wrong['balance'], 0)
        self.assertTrue(all(not r['enabled'] for r in wrong['buy_rows'] if r['price'] > 0))
        self.assertEqual(advisor(self.session, city=v['city'], venue=v['venue'])['balance'], v['balance'])
        with TemporaryDirectory() as temp:
            path = Path(temp) / 'after-sale.c7py'
            save(self.session.controller, path)
            restored = ConsoleSession(load(path))
            self.assertEqual(advisor(restored, city=v['city'], venue=v['venue'])['balance'], v['balance'])
            self.assertEqual(advisor(restored, city=v['city'], venue=other_id)['balance'], 0)

    def test_lease_uses_only_market_balance_and_stale_or_cross_venue_tokens_cannot_spend(self):
        horseman = next(i for i, unit in enumerate(self.game.scenario.rules.units) if unit.name == 'Horseman')
        self.assertFalse(can_train(self.game, self.city, horseman))
        opening = self.view
        wanted = select(opening, 'buy_rows', enabled=None, good='Horses', abstract=False)
        v = sell_surplus(self.session, opening, wanted['price'])
        horse = select(v, 'buy_rows', good='Horses', abstract=False)
        before = self.game.players[self.human].gold
        other = next(x['id'] for x in v['venues'] if x['id'] != v['venue'])
        self.assertIn('error', advisor(self.session, city=self.city.id, venue=other, accept=horse['action']))
        charged = accept_row(self.session, v, horse)
        self.assertTrue(can_train(self.game, self.city, horseman))
        self.assertEqual(self.game.players[self.human].gold, before)
        listing_fee = self.game.harbor_trade.accounts[v['venue'], self.human].foreign_fees
        self.assertEqual(charged['balance'], v['balance'] - horse['price'] + listing_fee)
        self.assertIn(
            'error', advisor(self.session, city=self.city.id, venue=v['venue'], accept=horse['action'])
        )
        self.assertEqual(
            advisor(self.session, city=self.city.id, venue=v['venue'])['balance'], charged['balance']
        )

    def test_hold_cancel_and_harvest_hit_the_same_market(self):
        funded = sell_surplus(self.session, self.view)
        food = select(funded, 'buy_rows', good='Food', quantity=3, abstract=False)
        pending = accept_row(self.session, funded, food)
        self.assertEqual(pending['balance'], funded['balance'])
        self.assertEqual(pending['available'], funded['available'] - food['price'])
        ledger = advisor(self.session, page='ledger')
        order = next(r for r in ledger['rows'] if r['action'] == 'Cancel food order')
        self.assertNotIn('error', advisor(self.session, page='ledger', accept=order['id']))
        v = advisor(self.session, city=self.city.id, venue=funded['venue'])
        self.assertEqual((v['balance'], v['available']), (funded['balance'], funded['available']))
        pending = accept_row(self.session, v, select(v, 'buy_rows', good='Food', quantity=3, abstract=False))
        restored = ConsoleSession(loads(dumps(self.session.controller)))
        saved = advisor(restored, city=self.city.id, venue=funded['venue'])
        self.assertEqual(
            (saved['balance'], saved['available'], saved['held']),
            (pending['balance'], pending['available'], pending['held']),
        )
        wallet = self.game.harbor_trade.wallets[(self.human, funded['venue'])]
        spent = wallet.purchase_gold
        self.game.turn += 1
        clear_harbor_markets(self.game)
        self.assertEqual(wallet.purchase_gold - spent, food['price'])
        self.assertEqual(self.game.harbor_trade.food_delta(self.city.id, self.human, self.game.turn), 3)
        v = advisor(self.session, city=self.city.id, venue=funded['venue'])
        self.assertEqual(v['available'], v['balance'])
        self.assertLessEqual(v['balance'], pending['balance'])
        report = PlayerRound(self.human, TreasuryUpdate(0, 0), None, (), (), (), (), ())
        self.assertTrue(any('food to Ostia' in notice[1] for notice in round_notices(self.game, report)))

    def test_readonly_and_disconnected_market_give_player_an_explanation(self):
        session = self.session
        opening = self.view
        bid = next(r for r in opening['sell_rows'] if r['enabled'])
        session.game.game_over = True
        readonly = advisor(session, city=self.city.id, venue=opening['venue'])
        self.assertFalse(readonly['editable'])
        self.assertTrue(all(not r['enabled'] for r in readonly['sell_rows'] + readonly['buy_rows']))
        self.assertIn(
            'turn', advisor(session, city=self.city.id, venue=opening['venue'], accept=bid['action'])['error']
        )
        session.game.game_over = False
        for c in self.game.cities:
            c.buildings.clear()
        removed = advisor(session, city=self.city.id, venue=opening['venue'], accept=bid['action'])
        self.assertIn('market', removed['error'].lower())
        none = advisor(session)
        self.assertEqual(
            (none['venue'], none['venues'], none['sell_rows'], none['buy_rows']), (-1, [], [], [])
        )
        self.assertIn('Marketplace', none['status'])

    def test_older_desk_request_cannot_buy_with_unfunded_local_account(self):
        view = advisor(self.session, page='resources', city=self.city.id, venue=self.city.id)
        option = next(r for r in view['rows'] if r['good'] == 'Iron' and not r['abstract'])
        self.assertFalse(option['enabled'])
        after = advisor(
            self.session, page='resources', city=self.city.id, venue=self.city.id, accept=option['action']
        )
        self.assertIn('error', after)
        self.assertFalse(self.game.harbor_trade.leases)

    def test_funded_purchase_terms_preview_actual_unlock_and_price(self):
        view = sell_surplus(self.session, self.view)
        peer = select(view, 'buy_rows', good='Horses', abstract=False)
        self.assertIn('Horseman', peer['detail'])
        self.assertIn('Lowest delivered price', peer['detail'])
        self.assertIn('Port calls', peer['breakdown'])
        vendor = select(view, 'buy_rows', enabled=None, good='Horses', abstract=True)
        self.assertIn('more than the lowest', vendor['detail'])
        self.assertIn('50% premium', vendor['breakdown'])
        self.assertGreater(vendor['price'], peer['price'])

    def test_peer_sale_spends_the_foreign_local_account_and_pays_the_seller_at_this_venue(self):
        desk = HarborMarket(self.game)
        buyer = next(c.owner for c in self.game.cities if c.name == 'Luoyang')
        venue = self.city.id
        # The customer's national treasury is already rich. Only its local sales can fund this bid.
        opening = advisor(self.session, city=self.city.id, venue=venue)
        self.assertFalse(
            any(r['kind'] == 'sale' and r['counterparty'] == 'China' for r in opening['sell_rows'])
        )
        for _ in range(2):
            desk.sell_to_vendor(max(desk.vendor_bids(buyer, venue=venue), key=lambda bid: bid.proceeds))
        funded = advisor(self.session, city=self.city.id, venue=venue)
        self.assertGreater(funded['balance'], 0)  # Rome collected venue fees without selling any goods yet.
        cheap = min((row for row in funded['buy_rows'] if row['price'] > 0), key=lambda row: row['price'])
        self.assertFalse(desk.book.opened(self.human, venue))
        self.assertFalse(cheap['enabled'])
        self.assertIn('error', advisor(self.session, city=self.city.id, venue=venue, accept=cheap['action']))
        credit = advisor(self.session, page='credit')
        lend = next(r for r in credit['rows'] if r['action'] == 'Fund market loan' and 'to China at Ostia' in r['label'])
        self.assertIn('credited', advisor(self.session, page='credit', accept=lend['id'])['notice'])
        funded = advisor(self.session, city=self.city.id, venue=venue)
        sale = select(funded, 'sell_rows', kind='sale', good='Wines', counterparty='China')
        cash = [p.gold for p in self.game.players]
        foreign_before = desk.book.balance(buyer, venue)
        cleared = accept_row(self.session, funded, sale)
        self.assertEqual(cleared['balance'] - funded['balance'], sale['price'])
        self.assertTrue(any(r['enabled'] for r in cleared['buy_rows']))
        self.assertLess(desk.book.balance(buyer, venue), foreign_before)
        self.assertEqual(cash, [p.gold for p in self.game.players])
        foreign_city = next(c for c in self.game.cities if c.name == sale['destination'])
        self.assertTrue(
            any(
                l.cargo.destination == foreign_city.id and l.cargo.seller == self.human
                for l in desk.book.leases
            )
        )

    def test_credit_margin_is_conditional_and_displays_first_payments(self):
        view = exchange(self.session, 'credit')
        quote = next(row for row in view['rows'] if row['action'] == 'Fund both loans')
        self.assertIn('if repaid', quote['label'])
        self.assertIn('defaults', quote['details'])
        self.assertIn('First customer payment', quote['breakdown'])
        before = self.game.players[self.human].gold
        exchange(self.session, 'credit', accept=quote['id'])
        self.assertEqual(self.game.players[self.human].gold, before)
        self.assertIn('already owe', exchange(self.session, 'credit')['status'])
        rows = exchange(self.session, 'ledger')['rows']
        self.assertTrue(any('You owe' in r['label'] for r in rows))
        self.assertTrue(any('owes you' in r['label'] for r in rows))
