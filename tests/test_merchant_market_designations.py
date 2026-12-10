"""Treasury funding and exchange designations through the player's desk."""
import json
from unittest import TestCase

from civ3_console.session import ConsoleSession
from openciv3.cities import CityBuilding
from openciv3.city_economy import city_commerce
from openciv3.city_lifecycle import transfer_city_state
from openciv3.harbor_order_book import post_listing
from openciv3.harbor_routes import is_market
from openciv3.harbor_trade import HarborMarket, point
from openciv3.savegame import dumps, load, loads

from harbor_shop_play import BOARD, accept_row, advisor, select


class MerchantDesignationsTests(TestCase):
    def setUp(self):
        self.session = ConsoleSession(load(BOARD))
        self.game = self.session.game
        self.owner = self.game.human_player
        self.ostia, self.puteoli, self.luoyang, self.carthage, _ = self.game.cities
        self.book = self.game.harbor_trade

    def designate(self, city):
        page = advisor(self.session, page='markets')
        row = next(row for row in page['rows'] if row['city'] == city.id)
        self.assertEqual(row['action'], 'Designate for trade')
        result = advisor(self.session, page='markets', accept=row['id'])
        self.assertIn('designated trade market', result['notice'])

    def test_select_one_exchange_per_landmass_and_lock_on_use(self):
        self.assertEqual(advisor(self.session)['venues'], [])
        self.assertIn('error', advisor(self.session, venue=self.ostia.id))
        market_building = next(i for i, building in enumerate(self.game.scenario.rules.buildings) if is_market(building))
        self.puteoli.buildings.append(CityBuilding(market_building, self.owner))
        self.designate(self.ostia)
        self.designate(self.puteoli)
        self.assertEqual(set(HarborMarket(self.game).markets), {self.puteoli.id})
        self.designate(self.ostia)

        # A standing offer is already a commitment of stock at this venue.
        wines = next(i for i, good in enumerate(self.game.scenario.rules.resources) if good.name == 'Wines')
        post_listing(HarborMarket(self.game), self.owner, self.ostia.id, 'ask', self.ostia.id, wines, 1, 90)
        locked = advisor(self.session, page='markets')
        other = next(row for row in locked['rows'] if row['city'] == self.puteoli.id)
        self.assertEqual(other['action'], '')
        self.assertIn('Ostia is locked as the designated market', other['details'])
        with self.assertRaisesRegex(ValueError, 'already started'):
            HarborMarket(self.game).designate(self.owner, self.puteoli.id)

        # A captured island can operate an independent exchange on its own landmass.
        self.session.controller.game = transfer_city_state(self.game, self.carthage, self.owner, conquered=True)
        self.game = self.session.game
        island = next(city for city in self.game.cities if city.id == self.carthage.id)
        self.assertNotEqual(self.game.world.tile_at(*point(island)).continent,
                            self.game.world.tile_at(*point(self.ostia)).continent)
        self.designate(island)
        restored = loads(dumps(self.session.controller)).game
        self.assertEqual(set(HarborMarket(restored).markets), {self.ostia.id, island.id})
        self.assertTrue(HarborMarket(restored).designated_market(self.ostia.id).locked)
        next(city for city in restored.cities if city.id == self.ostia.id).buildings.clear()
        with self.assertRaisesRegex(ValueError, 'already started'):
            HarborMarket(restored).designate(self.owner, self.puteoli.id)

    def test_treasury_deposit_opens_account_and_can_pay_for_a_purchase(self):
        self.designate(self.ostia)
        treasury = self.game.players[self.owner].gold
        credit = advisor(self.session, page='credit')
        deposit = next(row for row in credit['rows'] if row['label'] == 'Deposit 50 gold at Ostia')
        self.assertIn('Deposited 50 treasury gold', advisor(self.session, page='credit', accept=deposit['id'])['notice'])
        self.assertIn('error', advisor(self.session, page='credit', accept=deposit['id']))
        shop = advisor(self.session, city=self.ostia.id, venue=self.ostia.id)
        self.assertEqual((shop['available'], shop['held'], shop['first_sale_required']), (50, 0, False))
        self.assertEqual(self.game.players[self.owner].gold, treasury - 50)
        offer = select(shop, 'buy_rows', good='Iron', abstract=False)
        after = accept_row(self.session, shop, offer)
        wallet = self.book.wallets[self.owner, self.ostia.id]
        self.assertEqual((wallet.sales, wallet.loan_gold, wallet.treasury_gold, wallet.purchase_gold),
                         (0, 0, 50, offer['price']))
        self.assertEqual(after['available'], wallet.balance)
        self.assertEqual(self.game.players[self.owner].gold, treasury - 50)
        self.assertEqual(loads(dumps(self.session.controller)).game.harbor_trade.wallets[self.owner, self.ostia.id], wallet)

    def test_nonmerchant_markets_cannot_host_trade_or_accept_treasury_funding(self):
        self.designate(self.ostia)
        market = HarborMarket(self.game)
        self.assertIn(self.luoyang.id, market.market_buildings)
        self.assertNotIn(self.luoyang.id, market.markets)
        outsider = self.carthage.owner
        cash = self.game.players[outsider].gold
        self.assertIn(point(self.carthage), market.routes.ports)
        route = market.routes.delivery(outsider, point(self.carthage), point(self.ostia))
        self.assertIsNotNone(route)
        self.assertGreater(route.water, 0)
        with self.assertRaisesRegex(ValueError, 'merchant charter'):
            market.deposit(outsider, self.ostia.id, 10)
        with self.assertRaisesRegex(ValueError, 'merchant cities'):
            market.designate(self.luoyang.owner, self.luoyang.id)
        with self.assertRaises(ValueError):
            post_listing(market, outsider, self.luoyang.id, 'bid', self.carthage.id, 0, 1, 50)
        self.assertEqual(self.game.players[outsider].gold, cash)
        self.assertEqual(self.book.balance(outsider, self.ostia.id), 0)
        taxes = city_commerce(self.game, self.luoyang, 0).taxes
        rules = self.game.scenario.rules
        self.luoyang.buildings = [building for building in self.luoyang.buildings
                                  if not is_market(rules.buildings[building.building])]
        self.assertGreater(taxes, city_commerce(self.game, self.luoyang, 0).taxes)

    def test_invalid_or_out_of_turn_deposits_leave_both_balances_unchanged(self):
        self.designate(self.ostia)
        cash = self.game.players[self.owner].gold
        for value in (0, -1, True, 1.5, cash + 1):
            self.assertIn('error', advisor(self.session, page='credit', venue=self.ostia.id, deposit_gold=value))
        self.assertIn('error', advisor(self.session, page='credit', venue=self.luoyang.id, deposit_gold=1))
        self.game.game_over = True
        self.assertIn('error', advisor(self.session, page='credit', venue=self.ostia.id, deposit_gold=1))
        self.assertEqual((self.game.players[self.owner].gold, self.book.balance(self.owner, self.ostia.id)), (cash, 0))

    def test_existing_trade_establishes_a_locked_venue_when_loading_an_older_save(self):
        self.designate(self.ostia)
        self.book.sale(self.owner, self.ostia.id, 100)
        market = advisor(self.session, city=self.ostia.id, venue=self.ostia.id)
        accept_row(self.session, market, select(market, 'buy_rows', good='Iron', abstract=False))
        saved = json.loads(dumps(self.session.controller))
        ledger = saved['snapshot']['fields']['game']['fields']['harbor_trade']['fields']
        ledger.pop('designations')
        for _, wallet in ledger['wallets']:
            wallet['fields'].pop('treasury_gold')
        restored = loads(json.dumps(saved).encode()).game
        self.assertEqual(restored.harbor_trade.leases, self.book.leases)
        self.assertEqual(restored.harbor_trade.wallets, self.book.wallets)
        self.assertTrue(HarborMarket(restored).designated_market(self.ostia.id).locked)
