"""Public listings with one foreign visitor, and when all markets close."""
from pathlib import Path
import unittest

from openciv3.harbor_order_book import clear_listings, post_listing
from openciv3.harbor_trade import HarborMarket, clear_harbor_markets
from openciv3.savegame import load
from test_harbor_trade import city_chart


class VisitorTests(unittest.TestCase):
    def test_two_nations_can_post_without_the_human_trading_automatically(self):
        game = load(Path(__file__).resolve().parents[1] / 'scenarios/Merchant-Coast.c7py').game
        host = game.human_player
        guest = next(c.owner for c in game.cities if c.name == 'Luoyang')
        game.cities = [c for c in game.cities if c.owner in (host, guest)]
        surviving = {c.id for c in game.cities}
        game.ownership = {p: c for p, c in game.ownership.items() if c in surviving}
        next(c for c in game.cities if c.owner == guest).buildings.clear()
        for player in game.players:
            if player.civilization not in (host, guest) and player.included:
                player.defeated = True
        game.turn += 1
        market = HarborMarket(game, during_round=True)
        cash = game.players[host].gold
        clear_listings(market)
        self.assertTrue(any(r.owner == guest and r.market_owner == host for r in market.book.listings))
        self.assertFalse(any(r.owner == host for r in market.book.listings))
        self.assertEqual(game.players[host].gold, cash)
        for (owner, _), wallet in market.book.wallets.items():
            if owner == host:
                self.assertEqual((wallet.sales, wallet.purchases), (0, 0))

    def test_closure_of_last_market_returns_the_whole_bid_without_a_service_charge(self):
        game = city_chart()
        city = game.cities[0]
        book = game.harbor_trade
        post_listing(HarborMarket(game), city.owner, city.id, 'bid', city.id, 0, 1, 25)
        self.assertEqual(book.held(city.owner, city.id), 25)
        funds = book.balance(city.owner, city.id)
        for settlement in game.cities:
            settlement.buildings.clear()
        game.turn += 1
        clear_harbor_markets(game)
        self.assertFalse(book.listings)
        self.assertEqual(book.held(city.owner, city.id), 0)
        self.assertEqual(book.available(city.owner, city.id), funds)
        self.assertFalse(book.hosting_income)
        self.assertEqual(book.market_events[-1].kind, 'expired')
        self.assertIn(city.name, book.market_events[-1].message)
        self.assertIn(game.scenario.civilizations[city.owner].name, book.market_events[-1].message)
