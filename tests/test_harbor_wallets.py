"""Settlement invariants for the local market accounts."""
import json
import unittest

from openciv3.harbor_trade import HarborMarket, clear_harbor_markets
from openciv3.savegame import dumps, loads
from openciv3.trade_network import TradeNetwork

from test_harbor_trade import city_chart
from harbor_shop_play import port_session


def opening():
    return port_session(foreign=('Luoyang',)).controller


class HarborWalletTests(unittest.TestCase):
    def test_rich_nation_cannot_spend_without_a_sale_and_other_venues_do_not_share_proceeds(self):
        controller = opening()
        g = controller.game
        human, home = g.human_player, next(c for c in g.cities if c.name == 'Ostia')
        desk = HarborMarket(g)
        book = desk.book
        trade_good = next(i for i, r in enumerate(g.scenario.rules.resources) if r.name == 'Iron')
        wallets = lambda: [p.gold for p in g.players]
        treasury = wallets()
        self.assertGreater(treasury[human], 0)
        self.assertEqual(book.balance(human, home.id), 0)
        visible = desk.options(home, trade_good, 100, sponsor=human, manual=True, venue=home.id, include_unfunded=True)
        self.assertTrue(visible)
        self.assertFalse(desk.options(home, trade_good, 100, sponsor=human, manual=True, venue=home.id))
        with self.assertRaisesRegex(ValueError, 'Insufficient'):
            desk.settle(min(visible, key=lambda offer: offer.rank()))
        bid = max((b for b in desk.vendor_bids(human, venue=home.id) if b.order.resource is not None),
                  key=lambda b: b.proceeds)
        desk.sell_to_vendor(bid)
        self.assertEqual(wallets(), treasury)
        self.assertEqual(book.balance(human, home.id), bid.proceeds + bid.fee)
        self.assertEqual(book.wallets[human, home.id].vendor_sales, 1)
        self.assertEqual(book.wallets[human, home.id].fee_gold, bid.fee)
        self.assertFalse(desk.options(home, trade_good, 100, sponsor=human, manual=True, venue=2))
        offer = min(desk.options(home, trade_good, 100, sponsor=human, manual=True, venue=home.id),
                    key=lambda o: o.rank())
        self.assertIsNotNone(offer.cargo.seller)
        desk.settle(offer, lease_starts_next_turn=True)
        self.assertEqual(book.balance(human, home.id), bid.proceeds + offer.price.market_fee - offer.price.buyer_cost)
        self.assertEqual(book.wallets[offer.cargo.seller, home.id].sales_gold, offer.price.seller_gold)
        self.assertEqual((offer.price.freight, offer.price.buyer_rate, book.accounts[home.id, human].waived_fees), (0, 0, 0))
        self.assertEqual(wallets(), treasury)
        saved = loads(dumps(controller)).game
        self.assertEqual(saved.harbor_trade.wallets, book.wallets)
        self.assertEqual(saved.harbor_trade.vendor_leases, book.vendor_leases)
        self.assertTrue(TradeNetwork(saved).resources_available(saved.cities[home.id]).get(trade_good))

    def test_fee_only_balance_unlocks_only_after_a_positive_personal_sale_at_that_venue(self):
        game = city_chart(funded=False, home_market=True)
        home, farm, other = game.cities
        desk = HarborMarket(game)
        book = desk.book
        owner = home.owner
        bid = next(b for b in desk.vendor_bids(farm.owner, venue=home.id) if b.order.resource == 0)
        desk.sell_to_vendor(bid)
        self.assertGreater(bid.fee, 0)
        self.assertEqual(book.balance(owner, home.id), bid.fee)
        self.assertFalse(book.opened(owner, home.id))
        self.assertEqual(book.held(owner, home.id), 0)
        book.service_fee(owner, home.id, 100)
        self.assertEqual(book.available(owner, home.id), 0)
        with self.assertRaisesRegex(ValueError, 'Insufficient'):
            book.pay(owner, home.id, 0)
        with self.assertRaisesRegex(ValueError, 'Invalid sale'):
            book.sale(owner, home.id, 0)
        quote = next(q for q in desk.options(home, 0, 100, sponsor=owner, manual=True, venue=home.id,
                                             include_unfunded=True) if q.cargo.seller is None)
        self.assertGreaterEqual(book.balance(owner, home.id), quote.price.buyer_cost)
        self.assertFalse(desk.funded(quote))
        with self.assertRaisesRegex(ValueError, 'Insufficient'):
            desk.settle(quote)
        home.food_stored = 18
        abroad = next(b for b in desk.vendor_bids(owner, venue=other.id) if b.order.quantity == 6)
        desk.sell_to_vendor(abroad)
        self.assertTrue(book.opened(owner, other.id))
        self.assertFalse(book.opened(owner, home.id))
        self.assertEqual(book.available(owner, home.id), 0)
        local = next(b for b in desk.vendor_bids(owner, venue=home.id) if b.order.quantity == 6)
        desk.sell_to_vendor(local)
        self.assertTrue(book.opened(owner, home.id))
        funds = bid.fee + 100 + local.proceeds + local.fee
        self.assertEqual(book.available(owner, home.id), funds)
        self.assertTrue(desk.funded(quote))
        desk.settle(quote)
        self.assertEqual(book.available(owner, home.id), funds - quote.price.buyer_cost)

    def test_broker_must_finance_wholesale_from_its_own_local_wallet(self):
        game = city_chart(funded=False)
        dest, farm, host = game.cities
        desk = HarborMarket(game)
        book = desk.book
        book.sale(dest.owner, host.id, 100)
        possible = desk.options(dest, 0, 100, sponsor=host.owner, broker=True, venue=host.id, include_unfunded=True)
        quote = min(possible,key=lambda q:q.rank())
        book.sale(host.owner, dest.id, 500)
        book.service_fee(host.owner, host.id, quote.price.seller_gold)
        self.assertFalse(desk.funded(quote))
        treasury = [p.gold for p in game.players]
        with self.assertRaisesRegex(ValueError, 'Insufficient'):
            desk.settle(quote)
        book.sale(host.owner, host.id, quote.price.seller_price)
        desk.settle(quote)
        merchant = book.wallets[host.owner, host.id]
        self.assertEqual(merchant.purchase_gold, quote.price.seller_price)
        self.assertEqual(merchant.balance, quote.price.seller_gold + quote.price.seller_price
                         + quote.price.broker_gold + quote.price.market_fee)
        self.assertEqual(book.balance(farm.owner, host.id),quote.price.seller_gold)
        self.assertEqual(book.balance(dest.owner, host.id),100 - quote.price.buyer_cost)
        self.assertEqual(book.balance(host.owner, dest.id),500)
        self.assertEqual(treasury,[p.gold for p in game.players])

    def test_selling_stored_food_physically_removes_the_lot_and_refuses_a_replayed_quote(self):
        controller = opening()
        g = controller.game
        desk = HarborMarket(g)
        c = g.cities[0]
        c.food_stored = 18
        bid = next(b for b in desk.vendor_bids(c.owner,venue=c.id) if b.order.source_city == c.id and b.order.quantity == 6)
        before = [p.gold for p in g.players]
        desk.sell_to_vendor(bid)
        self.assertEqual(c.food_stored,12)
        with self.assertRaisesRegex(ValueError, 'changed'):
            desk.sell_to_vendor(bid)
        fresh = next(b for b in desk.vendor_bids(c.owner,venue=c.id) if b.order.source_city == c.id and b.order.quantity == 6)
        self.assertNotEqual(fresh,bid)
        self.assertEqual(c.food_stored,12)
        self.assertEqual(before,[p.gold for p in g.players])

    def test_vendor_lease_keeps_last_copy_blocks_repeated_peer_and_vendor_sale_and_expires(self):
        game = city_chart(funded=False, home_market=True)
        dest, farm, host = game.cities
        first, stale = HarborMarket(game), HarborMarket(game)
        bid = next(b for b in first.vendor_bids(farm.owner,venue=dest.id) if b.order.resource == 0)
        stale_bid = next(b for b in stale.vendor_bids(farm.owner,venue=host.id) if b.order.resource == 0)
        first.sell_to_vendor(bid)
        self.assertEqual(TradeNetwork(game).resources_available(farm),{0:1})
        self.assertFalse(stale.surplus_resources(farm.owner))
        with self.assertRaisesRegex(ValueError,'changed'):
            stale.sell_to_vendor(stale_bid)
        self.assertFalse(any(q.cargo.seller == farm.owner for q in first.options(dest,0,100,include_unfunded=True)))
        self.assertEqual(first.book.balance(farm.owner,dest.id),bid.proceeds)
        self.assertEqual(first.book.balance(dest.owner,dest.id),bid.fee)
        # Closing/reopening the first venue cannot auction the same prepaid
        # deposit again at another city inside the prepaid term.
        old = dest.buildings[:]
        dest.buildings.clear()
        closed = HarborMarket(game)
        self.assertFalse(any(b.order.resource == 0 for b in closed.vendor_bids(farm.owner, venue=host.id)))
        dest.buildings[:] = old
        reopened = HarborMarket(game)
        self.assertFalse(any(b.order.resource == 0 for b in reopened.vendor_bids(farm.owner, venue=dest.id)))
        expiry = first.book.vendor_leases[0].expires
        game.turn = expiry
        self.assertEqual(TradeNetwork(game).resources_available(farm),{0:2})
        self.assertEqual(first.book.vendor_leases,[])
        self.assertEqual(first.book.balance(farm.owner,dest.id),bid.proceeds + bid.commission)

    def test_food_holds_cover_whole_price_and_cannot_be_spent_on_a_resource_before_harvest(self):
        controller = opening()
        g = controller.game
        city = g.cities[0]
        desk = HarborMarket(g)
        book = desk.book
        offer = next(q for q in desk.food_options(city,sponsor=city.owner,venue=city.id,manual=True,include_unfunded=True)
                     if q.cargo.quantity == 3 and q.cargo.seller is None)
        book.sale(city.owner, city.id, offer.price.buyer_cost)
        desk.schedule_food(offer, city.owner)
        self.assertEqual(book.available(city.owner,city.id),0)
        self.assertEqual(book.held(city.owner,city.id), offer.price.buyer_cost)
        self.assertEqual(book.balance(city.owner,city.id),offer.price.buyer_cost)
        with self.assertRaisesRegex(ValueError, 'Insufficient'):
            book.pay(city.owner,city.id,1)
        restored = loads(dumps(controller)).game
        self.assertEqual(restored.harbor_trade.available(city.owner,city.id),0)
        restored.turn += 1
        clear_harbor_markets(restored)
        self.assertFalse(restored.harbor_trade.orders)
        self.assertGreaterEqual(restored.harbor_trade.food_delta(city.id,city.owner,restored.turn),3)
        self.assertEqual(restored.harbor_trade.wallets[city.owner,city.id].purchase_gold,offer.price.buyer_cost)
        self.assertEqual(restored.harbor_trade.wallets[city.owner,city.id].vendor_purchases,1)
        self.assertEqual(g.players[city.owner].gold,restored.players[city.owner].gold)

    def test_legacy_accounts_do_not_convert_revenue_or_treasury_into_wallet_money(self):
        controller = opening()
        game, book = controller.game, controller.game.harbor_trade
        book.receipts[game.human_player] = 200
        envelope = json.loads(dumps(controller))
        fields = envelope['snapshot']['fields']['game']['fields']['harbor_trade']['fields']
        fields.pop('wallets',None); fields.pop('vendor_leases',None)
        restored = loads(json.dumps(envelope).encode()).game
        self.assertEqual(restored.harbor_trade.wallets,{})
        self.assertEqual(restored.harbor_trade.receipts,book.receipts)
        self.assertEqual(restored.players[game.human_player].gold,game.players[game.human_player].gold)

    def test_old_unfunded_food_orders_are_released_with_a_ledger_notice(self):
        controller = opening()
        desk = HarborMarket(controller.game)
        city = desk.cities[0]
        quote = next(q for q in desk.food_options(city, sponsor=city.owner, venue=city.id, manual=True,
                                                 include_unfunded=True) if q.cargo.seller is None)
        desk.book.sale(city.owner, city.id, quote.price.buyer_cost)
        desk.schedule_food(quote, city.owner)
        envelope = json.loads(dumps(controller))
        record = envelope['snapshot']['fields']['game']['fields']['harbor_trade']['fields']
        del record['wallets'], record['vendor_leases'], record['order_funding'], record['orders'][0]['fields']['wholesale_limit']
        restored = loads(json.dumps(envelope).encode()).game
        self.assertFalse(restored.harbor_trade.orders)
        self.assertFalse(restored.harbor_trade.wallets)
        self.assertIn('no market funds reserved', restored.harbor_trade.entries[-1].message)

    def test_save_validates_or_releases_holds_from_legacy_fee_only_wallet(self):
        controller = opening()
        desk = HarborMarket(controller.game)
        city = desk.cities[0]
        quote = next(q for q in desk.food_options(city, sponsor=city.owner, venue=city.id, manual=True,
                                                 include_unfunded=True) if q.cargo.seller is None)
        price = quote.price.buyer_cost
        desk.book.sale(city.owner, city.id, price)
        desk.schedule_food(quote, city.owner)
        envelope = json.loads(dumps(controller))
        record = envelope['snapshot']['fields']['game']['fields']['harbor_trade']['fields']
        wallet = record['wallets'][0][1]['fields']
        # A previous-version fee-only account had already spent two gold and
        # had also reserved one fully funded order under the earlier rule.
        wallet.update(sales_gold=0, sales=0, purchase_gold=2, purchases=1, fee_gold=price+2)
        with self.assertRaises(ValueError):
            loads(json.dumps(envelope).encode())
        del record['order_funding']
        wallet['fee_gold'] -= 1
        with self.assertRaises(ValueError):
            loads(json.dumps(envelope).encode())
        wallet['fee_gold'] += 1
        migrated = loads(json.dumps(envelope).encode())
        for game in (migrated.game, loads(dumps(migrated)).game):
            book = game.harbor_trade
            self.assertFalse(book.orders)
            self.assertEqual(book.balance(city.owner, city.id), price)
            self.assertEqual(book.wallets[city.owner, city.id].purchases, 1)
            self.assertEqual(book.held(city.owner, city.id), 0)
            self.assertEqual(book.available(city.owner, city.id), 0)
            self.assertFalse(book.opened(city.owner, city.id))
            self.assertIn('first sell goods', book.entries[-1].message)

    def test_unfunded_ai_can_place_a_standing_sale_without_using_national_cash(self):
        g = city_chart(funded=False)
        farm = g.cities[1]
        previous = [p.gold for p in g.players]
        desk = HarborMarket(g,during_round=True)
        for venue in desk.markets:
            desk.book.service_fee(farm.owner, venue, 100)
        desk.sell_for_ai(farm.owner, resource_only=True)
        self.assertTrue(any(owner == farm.owner and w.vendor_sales and w.balance > 0
                            for (owner,_),w in desk.book.wallets.items()))
        self.assertEqual(previous,[p.gold for p in g.players])


if __name__ == '__main__':
    unittest.main()
