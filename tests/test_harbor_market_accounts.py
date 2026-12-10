"""Per-venue reports follow cleared cash and volume across saves and rulers."""
import json
import unittest

from civ3_console.harbor_exchange import exchange
from civ3_console.session import ConsoleSession
from openciv3.harbor_trade_state import MarketAccount
from openciv3.savegame import dumps, loads

from harbor_shop_play import charter_market, port_session


def established_session():
    session = port_session()
    # These reporting tests begin after every trader has made local sales.
    for city in session.game.cities:
        for p in session.game.players:
            if p.civilization and p.included:
                session.game.harbor_trade.sale(p.civilization, city.id, 150)
    return session


class MarketAccountsTests(unittest.TestCase):
    def test_paid_fees_margin_and_waived_own_fees_survive_save(self):
        session = established_session()
        game, book = session.game, session.game.harbor_trade
        ostia = next(c for c in game.cities if c.name == 'Ostia')
        puteoli = next(c for c in game.cities if c.name == 'Puteoli')
        resell = next(r for r in exchange(session, 'resell')['rows'] if r['group'] == 'Iron')
        initial = book.balance(game.human_player, ostia.id)
        exchange(session, 'resell', accept=resell['id'])
        key = ostia.id, ostia.owner
        record = book.accounts[key]
        self.assertEqual((record.shipments, record.foreign_buyers, record.foreign_fees,
                          record.resale_margin, record.resales, record.waived_fees), (1, 1, 2, resell['price'], 1, 0))
        self.assertEqual(book.balance(ostia.owner, ostia.id) - initial, record.foreign_fees + record.resale_margin)

        buy = next(r for r in exchange(session, 'resources', ostia.id)['rows']
                   if r['group'] == 'Horses' and r['supplier'] == 'Carthage')
        cost = int(buy['label'].split()[0])
        prior_volume = record.delivered_gold
        exchange(session, 'resources', ostia.id, buy['id'])
        self.assertEqual((record.shipments, record.foreign_buyers, record.leases, record.waived_fees), (2,1,2,0))
        self.assertEqual((record.foreign_fees, record.resale_margin), (4,resell['price']))
        self.assertEqual(record.delivered_gold - prior_volume, cost)

        food = exchange(session, 'food', ostia.id)['rows'][0]
        exchange(session, 'food', ostia.id, food['id'])
        self.assertEqual((record.shipments, record.food), (2,0))
        restored = ConsoleSession(loads(dumps(session.controller)))
        self.assertEqual(restored.game.harbor_trade.accounts, book.accounts)
        view = exchange(restored, 'markets')
        city = next(r for r in view['rows'] if r['city'] == ostia.id)
        self.assertIn(f'{4 + resell["price"]} local gold', city['label'])
        self.assertIn('Handling falls to 1 at size 6', city['details'])
        self.assertIn('Build a Marketplace', next(r['details'] for r in view['rows'] if r['city'] == puteoli.id))
        self.assertEqual(city['desk'], 'shop')

    def test_cleared_food_counts_once_without_relabeling_previous_government(self):
        session = established_session()
        game, book = session.game, session.game.harbor_trade
        city = next(c for c in game.cities if c.name == 'Ostia')
        foreign = next(p.civilization for p in game.players if p.civilization not in (0, city.owner))
        book.accounts[city.id, foreign] = MarketAccount(shipments=1, foreign_buyers=1, delivered_gold=40,
                                                        foreign_fees=5, leases=1)
        from openciv3.harbor_trade import HarborMarket
        m = HarborMarket(game, during_round=True)
        quote = next(q for q in m.food_options(city, sponsor=city.owner, manual=True)
                     if q.cargo.market == city.id and q.cargo.quantity == 3)
        m.settle(quote)
        record = book.accounts[city.id, city.owner]
        self.assertEqual((record.shipments, record.food, record.leases, record.resales), (1,3,0,0))
        self.assertEqual(record.waived_fees, 0)
        self.assertEqual(record.foreign_fees, quote.price.market_fee)
        self.assertIn(f'{quote.price.market_fee} local gold', exchange(session, 'markets')['rows'][0]['label'])

    def test_second_market_on_a_different_landmass_is_an_independent_venue(self):
        session = established_session()
        game, book = session.game, session.game.harbor_trade
        ostia, puteoli = (next(c for c in game.cities if c.name == name) for name in ('Ostia', 'Puteoli'))
        from openciv3.cities import CityBuilding
        from openciv3.harbor_routes import is_market
        from openciv3.harbor_trade import HarborMarket
        index = next(i for i, building in enumerate(game.scenario.rules.buildings) if is_market(building))
        puteoli.buildings.append(CityBuilding(index, puteoli.owner))
        # Give the two ports different landmass IDs for the multi-exchange report.
        from dataclasses import replace
        game.world = game.scenario.world = replace(game.world, tiles=tuple(
            replace(tile, continent=99) if (tile.x, tile.y) == (puteoli.x, puteoli.y) else tile
            for tile in game.world.tiles))
        charter_market(game, puteoli)
        market = HarborMarket(game)
        for city, name in ((ostia, 'Iron'), (puteoli, 'Horses')):
            good = next(i for i, r in enumerate(game.scenario.rules.resources) if r.name == name)
            quote = next(q for q in market.options(city, good, 100, sponsor=city.owner, manual=True)
                         if q.cargo.market == city.id and q.cargo.seller is not None)
            market.settle(quote)
        for city in (ostia, puteoli):
            self.assertEqual(book.accounts[city.id, city.owner].leases, 1)
            self.assertEqual(book.accounts[city.id, city.owner].shipments, 1)
        rows = exchange(session, 'markets')['rows']
        self.assertTrue(all('Market + harbor' in row['label'] and 'Shipments cleared 1' in row['details'] for row in rows))

    def test_older_national_accounts_stay_unassigned_instead_of_guessing(self):
        session = established_session()
        game = session.game
        game.turn = 17
        from dataclasses import replace
        session.controller._human_turn = replace(session.controller.human_turn, turn=game.turn)
        game.harbor_trade.receipts[game.human_player] = 50
        game.harbor_trade.margins[game.human_player] = 12
        old = json.loads(dumps(session.controller))
        members = old['snapshot']['fields']['game']['fields']['harbor_trade']['fields']
        del members['accounts'], members['accounts_since']
        restored = ConsoleSession(loads(json.dumps(old).encode()))
        book = restored.game.harbor_trade
        self.assertEqual((book.accounts, book.accounts_since), ({},17))
        view = exchange(restored, 'markets')
        self.assertTrue(all('0 local gold' in r['label'] for r in view['rows']))
        self.assertIn('national totals remain unassigned', view['status'])
        self.assertEqual((view['market_receipts'], view['resale_margin']), (50,12))
        restored_again = loads(dumps(restored.controller))
        self.assertEqual(restored_again.game.harbor_trade.accounts_since, 17)
        self.assertEqual(restored_again.game.harbor_trade.accounts, {})
