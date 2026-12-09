"""Play mutually exclusive opening lines on the shipped board using the live game."""
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
from random import Random
from dataclasses import replace

from civ3_console.session import ConsoleSession
from civ3_console.reference_host import ReferenceHost
from openciv3.city_governor import first_ungovernable_city
from openciv3.harbor_trade import HarborMarket
from openciv3.harbor_policy import HANDWRITTEN, learned_model, policy_for
from openciv3.production_eligibility import can_train
from openciv3.diplomacy import Relationship
from openciv3.savegame import load
from openciv3.trade_network import TradeNetwork
from openciv3.turn_controller import AITradePause, HumanTurn, RoundAdvanced
from openciv3.treasury import settle_treasury
from openciv3.world import Overlay

from harbor_shop_play import BOARD, accept_row, advisor, select, sell_surplus


def buy_iron(session):
    view = advisor(session, city=0, venue=0)
    cost = select(view, 'buy_rows', enabled=None, good='Iron', abstract=False)['price']
    view = sell_surplus(session, view, cost)
    return accept_row(session, view, select(view, 'buy_rows', good='Iron', abstract=False))


def next_turn(session):
    game = session.game
    controller = session.controller
    controller.end_human_turn(turn=game.turn)
    seen_rounds = 0
    for _ in range(64):
        event = controller.advance()
        if isinstance(event, AITradePause):
            controller.respond_to_trade(accept=False)
        elif isinstance(event, RoundAdvanced):
            seen_rounds += 1
        elif isinstance(event, HumanTurn):
            assert seen_rounds == 1
            return
    raise AssertionError('Expected another human turn')


class MerchantCoastTests(TestCase):
    def setUp(self):
        self.session = ConsoleSession(load(BOARD))
        self.game = self.session.game
        self.city = self.game.cities[0]
        self.iron = next(i for i, g in enumerate(self.game.scenario.rules.resources) if g.name == 'Iron')

    def test_paired_first_harvest_and_queue_progress(self):
        baseline = ConsoleSession(load(BOARD))
        fed = self.session
        supplied = ConsoleSession(load(BOARD))
        v = advisor(fed, city=self.city.id, venue=self.city.id)
        food = select(v, 'buy_rows', enabled=None, good='Food', quantity=3, abstract=False, supplier='China')
        v = sell_surplus(fed, v, food['price'])
        accept_row(fed, v, select(v, 'buy_rows', good='Food', quantity=3, abstract=False, supplier='China'))
        buy_iron(supplied)
        self.assertTrue(can_train(supplied.game, supplied.game.cities[0], self.city.producing_unit))
        self.assertFalse(can_train(baseline.game, baseline.game.cities[0], self.city.producing_unit))
        queued = baseline.game.cities[0].shields_stored
        for branch in (baseline, fed, supplied):
            next_turn(branch)
        self.assertEqual((baseline.game.cities[0].size, fed.game.cities[0].size), (4, 5))
        self.assertEqual(baseline.game.cities[0].shields_stored, queued)
        self.assertGreater(supplied.game.cities[0].shields_stored, queued)
        self.assertFalse(fed.game.harbor_trade.orders)

    def test_wallet_buys_the_premium_fallback_when_no_peer_goods_can_reach_port(self):
        # Break trade with the iron exporter. The harbor can still reach abstract merchants.
        # Start with real proceeds from that venue before contact is lost.
        human = self.game.human_player
        before = self.game.players[human].gold
        view = advisor(self.session, city=self.city.id, venue=self.city.id)
        peer_cost = select(view, 'buy_rows', enabled=None, good='Iron', abstract=False)['price']
        vendor_cost = select(view, 'buy_rows', enabled=None, good='Iron', abstract=True)['price']
        self.assertGreater(vendor_cost, peer_cost)
        exporter = next(c.owner for c in self.game.cities if c.name == 'Luoyang')
        self.game.diplomacy.relationships[human, exporter] = Relationship(at_war=True)
        view = advisor(self.session, city=self.city.id, venue=self.city.id)
        self.assertFalse(any(r['good'] == 'Iron' and not r['abstract'] for r in view['buy_rows']))
        ask = select(view, 'buy_rows', enabled=None, good='Iron', abstract=True)
        view = sell_surplus(self.session, view, ask['price'])
        offer = select(view, 'buy_rows', good='Iron', abstract=True)
        cleared = accept_row(self.session, view, offer)
        self.assertEqual(cleared['balance'], view['balance'] - offer['price'])
        self.assertEqual(self.game.players[human].gold, before)
        self.assertTrue(can_train(self.game, self.city, self.city.producing_unit))

    def test_goods_are_offered_by_the_exchange_instead_of_the_diplomacy_panel(self):
        host = ReferenceHost()
        host.session = self.session
        diplomacy = json.loads(host.request('trade_options', ['China']))
        self.assertEqual(diplomacy['give']['resources'], [])
        self.assertEqual(diplomacy['receive']['resources'], [])
        shop = advisor(self.session, city=self.city.id, venue=self.city.id)
        self.assertIsNotNone(select(shop, 'buy_rows', enabled=None, good='Iron', abstract=False))

    def test_live_rights_revalidated_without_reopening_exchange(self):
        for disruption in ('war', 'road', 'closing'):
            with self.subTest(disruption=disruption):
                session = ConsoleSession(load(BOARD))
                game = session.game
                buy, _, farm, *_ = game.cities
                buy_iron(session)
                self.assertEqual(TradeNetwork(game).resources_available(buy)[self.iron], 1)
                if disruption == 'war':
                    game.diplomacy.relationships[buy.owner, farm.owner] = Relationship(at_war=True)
                elif disruption == 'road':
                    game.world = replace(game.world, tiles=tuple(
                        replace(t, overlays=t.overlays & ~(Overlay.ROAD | Overlay.RAILROAD))
                        if 12 <= t.x <= 14 and t.y <= 12 else t for t in game.world.tiles))
                    game.scenario.world = game.world
                else:
                    buy.buildings[:] = [b for b in buy.buildings
                                        if game.scenario.rules.buildings[b.building].name != 'Marketplace']
                self.assertNotIn(self.iron, TradeNetwork(game).resources_available(buy))
                self.assertFalse(game.harbor_trade.leases)
                self.assertTrue(any('lost' in e.message for e in game.harbor_trade.entries))

    def test_playable_roster_uses_both_policies_at_harvest_across_save_and_load(self):
        host = ReferenceHost()
        host.harbor_trade = host.experimental_ai = True
        host.request('load', [str(BOARD)])
        profile = learned_model()[1]
        wants = HarborMarket.resource_wanted
        seen = {}

        def record(desk, city, *, manual=False):
            if desk.during_round and not manual:
                seen.setdefault(desk.game.turn, {})[city.owner] = policy_for(desk.game, city.owner)
            return wants(desk, city, manual=manual)

        with TemporaryDirectory() as temp, patch.object(HarborMarket, 'resource_wanted', record):
            next_turn(host.session)
            path = str(Path(temp) / 'after-trade.c7py')
            host.request('save', [path])
            host.request('load', [path])
            next_turn(host.session)
        for turn in (1, 2):
            self.assertNotIn(host.session.game.human_player, seen[turn])
            self.assertEqual(set(seen[turn].values()), {profile, HANDWRITTEN})
        self.assertEqual(seen[1], seen[2])

    def test_governor_forecast_cannot_expire_a_live_lease(self):
        session = self.session
        buy_iron(session)
        book = self.game.harbor_trade
        self.game.turn = book.leases[0].expires - 1
        self.assertIn(self.iron, TradeNetwork(self.game).resources_available(self.city))
        entries = book.entries.copy()
        first_ungovernable_city(self.game, self.game.human_player)
        self.assertEqual(len(book.leases), 1)
        self.assertEqual(book.entries, entries)
        self.assertIn(self.iron, TradeNetwork(self.game).resources_available(self.city))

    def test_only_the_funded_merchant_can_confirm_the_resale_of_farms_spare_iron(self):
        desk = HarborMarket(self.game)
        destination = next(c for c in self.game.cities if c.name == 'Carthage')
        human = self.game.human_player
        venue = self.city.id
        # A local loan funds the customer. The merchant also needs independent working capital.
        credit = advisor(self.session, page='credit')
        lend = next(r for r in credit['rows'] if r['action'] == 'Fund market loan' and 'to Carthage' in r['label'])
        self.assertIn('credited', advisor(self.session, page='credit', accept=lend['id'])['notice'])
        sell_surplus(self.session, advisor(self.session, venue=venue), 60)
        self.assertFalse(any(q.cargo.brokered and q.cargo.market_owner == human
                             for q in desk.options(destination, self.iron, 100)))
        market = advisor(self.session, city=self.city.id, venue=venue)
        deal = select(market, 'sell_rows', kind='resale', good='Iron', counterparty='Carthage')
        cash = [p.gold for p in self.game.players]
        foreign_before = desk.book.balance(destination.owner, venue)
        fees = desk.book.receipts.get(human, 0)
        updated = accept_row(self.session, market, deal)
        self.assertEqual(updated['balance'] - market['balance'], deal['price'] + desk.book.receipts[human] - fees)
        self.assertLess(desk.book.balance(destination.owner, venue), foreign_before)
        self.assertEqual(cash, [p.gold for p in self.game.players])
        self.assertTrue(any(l.cargo.destination == destination.id and l.cargo.brokered for l in desk.book.leases))
        self.assertFalse(any(r['good'] == 'Iron' and not r['abstract'] for r in updated['buy_rows']))
        self.assertTrue(any(r['good'] == 'Iron' and r['abstract'] for r in updated['buy_rows']))

    def test_standard_harbor_bankruptcy_cuts_unsustainable_upkeep(self):
        game = self.game
        player = game.players[game.human_player]
        self.assertFalse(game.diplomacy.experimental)
        player.gold = 0
        rules = game.scenario.rules
        market = next(i for i, b in enumerate(rules.buildings) if b.name == 'Marketplace')
        game.scenario.rules = replace(rules, buildings=tuple(replace(b, maintenance_cost=10000)
            if i == market else b for i, b in enumerate(rules.buildings)))
        outcome = settle_treasury(game, player, rng=Random(0))
        self.assertIn((self.city.id, market), outcome.removed_buildings)
        self.assertGreaterEqual(player.gold, 0)
