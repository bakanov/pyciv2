from dataclasses import replace
from contextlib import chdir
from pathlib import Path
import unittest

from civ3_ai.worker_ai import plan_worker
from civ3_console.native_api import (city_interface_data, confirm_unit_order, render_data,
                                    unit_order_quote, worker_orders_interface)
from civ3_console.session import ConsoleSession
from openciv3.bombardment import damage_improvement
from openciv3.building_rules import is_regular_harbor, is_trade_harbor
from openciv3.city_economy import city_food
from openciv3.city_lifecycle import transfer_city_state
from openciv3.city_production import advance_building_production_state, create_city_unit
from openciv3.harbor_trade import HarborMarket, enable_harbor_trade, point
from openciv3.improvement_render import COBBLESTONE_TEXTURE
from openciv3.pathfinding import find_path, movement_cost
from openciv3.production_cost import city_building_cost
from openciv3.production_eligibility import can_build, select_building
from openciv3.research import acquire_technology_result
from openciv3.savegame import dumps, load, loads
from openciv3.trade_network import TradeNetwork
from openciv3.worker_jobs import advance_worker_state, assign_worker_job
from openciv3.worker_rules import can_work, order_key, replaced_improvements
from openciv3.world import Overlay
from openciv3.yields import tile_yield

from harbor_shop_play import BOARD, charter_market


class TradeInfrastructureTests(unittest.TestCase):
    def setUp(self):
        self.controller = load(BOARD)
        self.game = self.controller.game
        self.rules = self.game.scenario.rules
        self.ostia = next(c for c in self.game.cities if c.name == 'Ostia')
        charter_market(self.game, self.ostia)
        self.carthage = next(c for c in self.game.cities if c.name == 'Carthage')
        self.worker = next(u for u in self.game.units if self.rules.units[u.prototype].name == 'Worker')
        self.player = self.game.players[self.worker.owner]
        self.construction = self.tech('Construction')
        self.monarchy = self.tech('Monarchy')
        self.cobble_job = self.job('BuildCobblestoneRoad')
        self.basic_job = self.job('BuildRoad')
        self.basic_harbor = next(i for i, b in enumerate(self.rules.buildings) if is_regular_harbor(b))
        self.trade_harbor = next(i for i, b in enumerate(self.rules.buildings) if is_trade_harbor(b))

    def tech(self, name):
        return next(i for i, tech in enumerate(self.rules.technologies) if tech.name == name)

    def job(self, key):
        return next(i for i, job in enumerate(self.rules.worker_jobs) if order_key(job) == key)

    def set_tiles(self, tiles, overlay):
        self.game.world = replace(self.game.world, tiles=tuple(
            replace(t, overlays=(t.overlays & ~(Overlay.ROAD | Overlay.COBBLESTONE_ROAD | Overlay.RAILROAD)) | overlay)
            if (t.x, t.y) in tiles else t for t in self.game.world.tiles))
        self.game.scenario.world = self.game.world
        knowledge = self.game.visibility[self.player.civilization]
        self.game.visibility[self.player.civilization] = knowledge.reveal(self.game.world, tiles)

    def build_harbor(self):
        self.player.known_technologies.add(self.monarchy)
        select_building(self.game, self.ostia, self.trade_harbor)
        self.ostia.shields_stored = city_building_cost(self.game, self.ostia, self.rules.buildings[self.trade_harbor])
        _, city, completed, _ = advance_building_production_state(self.game, self.ostia, 0)
        self.assertEqual(completed.building, self.trade_harbor)
        return city

    def test_worker_unlocks_paving_with_construction_and_completes_it(self):
        self.worker.x, self.worker.y = (16, 12)  # Ordinary road west of Ostia.
        original = self.game.world.tile_at(16, 12)
        self.assertTrue(original.overlays & Overlay.ROAD)
        self.player.known_technologies.discard(self.construction)
        self.assertFalse(can_work(self.game, self.worker, self.cobble_job))
        self.assertEqual(self.rules.worker_jobs[self.cobble_job].prerequisite, self.construction)
        self.assertTrue(any(b.name == 'Aqueduct' and b.required_advance == self.construction for b in self.rules.buildings))
        self.game, self.player, _ = acquire_technology_result(self.game, self.player, self.construction)
        self.assertTrue(can_work(self.game, self.worker, self.cobble_job))
        session = ConsoleSession(self.controller)
        session.units.select_tile(self.worker.x, self.worker.y, activate=True)
        self.assertIn('Cobblestone Road', worker_orders_interface(session))
        start = assign_worker_job(self.game, self.worker, self.cobble_job)
        completion = start
        for _ in range(25):
            if completion is not None:
                break
            self.worker, completion = advance_worker_state(self.game, self.worker)
        self.assertEqual(completion.job, self.cobble_job)
        paved = self.game.world.tile_at(16, 12)
        self.assertTrue(paved.overlays & Overlay.COBBLESTONE_ROAD)
        self.assertFalse(paved.overlays & Overlay.ROAD)
        self.assertFalse(can_work(self.game, self.worker, self.basic_job))
        self.assertTrue(self.game.world.tile_at(*point(self.ostia)).overlays & Overlay.COBBLESTONE_ROAD)
        damage_improvement(self.game, paved, Overlay.COBBLESTONE_ROAD)
        self.assertTrue(self.game.world.tile_at(16, 12).overlays & Overlay.ROAD)

    def test_paved_route_is_faster_and_keeps_regular_road_economy(self):
        line = [(x, 12) for x in range(18, 30, 2)]
        self.set_tiles(set(line), Overlay.ROAD)
        left, right = [self.game.world.tile_at(*p) for p in line[:2]]
        old_cost = movement_cost(self.game, self.player.civilization, left, right, respect_fog=False)
        civilization = self.game.scenario.civilizations[self.player.civilization]
        old_yield = tile_yield(left, self.player, civilization, self.rules)
        old_supply = TradeNetwork(self.game).resources_available(self.ostia)
        ordinary = HarborMarket(self.game).routes.delivery(self.player.civilization, line[0], line[-1])
        self.set_tiles(set(line), Overlay.COBBLESTONE_ROAD)
        left, right = [self.game.world.tile_at(*p) for p in line[:2]]
        self.assertAlmostEqual(movement_cost(self.game, self.player.civilization, left, right, respect_fog=False), old_cost / 2)
        self.assertEqual(tile_yield(left, self.player, civilization, self.rules), old_yield)
        self.assertEqual(TradeNetwork(self.game).resources_available(self.ostia), old_supply)
        paved = HarborMarket(self.game).routes.delivery(self.player.civilization, line[0], line[-1])
        self.assertEqual(paved.cobblestone, 5)
        self.assertLess(paved.gold, ordinary.gold)
        self.worker.x, self.worker.y = line[0]
        path = find_path(self.game, self.worker, self.game.world.tile_at(*line[-1]))
        self.assertTrue(path.reachable)
        self.assertLess(path.cost, 1)
        self.set_tiles({line[1]}, Overlay.ROAD)
        right = self.game.world.tile_at(*line[1])
        self.assertAlmostEqual(movement_cost(self.game, self.player.civilization, left, right, respect_fog=False), old_cost)

    def test_worker_lays_railroad_over_cobblestones(self):
        site = (16, 12)
        self.worker.x, self.worker.y = site
        center = point(self.ostia)
        self.set_tiles({site, center}, Overlay.COBBLESTONE_ROAD)
        rail_id = self.job('BuildRailroad')
        railroad = self.rules.worker_jobs[rail_id]
        self.assertFalse(can_work(self.game, self.worker, rail_id))
        self.game, self.player, _ = acquire_technology_result(self.game, self.player, railroad.prerequisite)
        self.assertFalse(can_work(self.game, self.worker, rail_id))
        deposits = dict(zip((site, center), railroad.required_resources, strict=True))
        self.game.world = replace(self.game.world, tiles=tuple(
            replace(tile, resource=deposits[point(tile)]) if point(tile) in deposits else tile
            for tile in self.game.world.tiles))
        self.game.scenario.world = self.game.world
        self.assertTrue(can_work(self.game, self.worker, rail_id))
        self.assertEqual(replaced_improvements(self.game.world.tile_at(*site), railroad), Overlay(0))
        paving = HarborMarket(self.game).routes.delivery(self.player.civilization, site, center)
        self.assertEqual(paving.cobblestone, 1)
        plan = plan_worker(self.game, self.worker)
        self.assertEqual((plan.job, plan.path.destination), (rail_id, site))

        session = ConsoleSession(self.controller)
        session.units.select_tile(*site, activate=True)
        self.assertIn('BuildRailroad', worker_orders_interface(session))
        token, detail = unit_order_quote(session, 'work', rail_id)
        self.assertEqual(detail['replaced'], [])
        message, _ = confirm_unit_order(session, 'work', rail_id, token, '')
        self.assertEqual(message, f'{railroad.name} started')
        self.game = session.game
        self.worker = next(unit for unit in self.game.units if unit.id == self.worker.id)
        completion = None
        for _ in range(25):
            if completion is not None:
                break
            self.worker, completion = advance_worker_state(self.game, self.worker)
        self.assertEqual(completion.job, rail_id)
        for location in (site, center):
            overlays = self.game.world.tile_at(*location).overlays
            self.assertTrue(overlays & Overlay.RAILROAD)
            self.assertFalse(overlays & Overlay.COBBLESTONE_ROAD)
        self.assertFalse(can_work(self.game, self.worker, self.cobble_job))
        rail = HarborMarket(self.game).routes.delivery(self.player.civilization, site, center)
        self.assertEqual((rail.rail, rail.cobblestone, rail.gold), (1, 0, paving.gold))

    def test_harbor_upgrade_requires_monarchy_and_charter_and_inherits_effects(self):
        regular, upgrade = (self.rules.buildings[i] for i in (self.basic_harbor, self.trade_harbor))
        self.assertEqual(upgrade.required_advance, self.monarchy)
        self.assertGreater(city_building_cost(self.game, self.ostia, upgrade),
                           city_building_cost(self.game, self.ostia, regular))
        self.assertFalse(can_build(self.game, self.ostia, self.trade_harbor))
        self.game.players[self.carthage.owner].known_technologies.add(self.monarchy)
        self.assertFalse(can_build(self.game, self.carthage, self.trade_harbor))
        before = city_food(self.game, self.ostia)
        completed = self.build_harbor()
        self.assertEqual(upgrade.effects, regular.effects)
        self.assertEqual(upgrade.maintenance_cost, regular.maintenance_cost)
        self.assertNotIn(self.basic_harbor, [b.building for b in completed.buildings])
        self.assertFalse(can_build(self.game, completed, self.basic_harbor))
        self.assertEqual(city_food(self.game, completed), before)
        ship = next(i for i, kind in enumerate(self.rules.units) if kind.name == 'Galley')
        self.assertGreater(create_city_unit(self.game, completed, ship).experience,
                           self.rules.global_rules[0].default_unit_experience)
        session = ConsoleSession(self.controller)
        self.assertIn('Trade Harbor', city_interface_data(session, completed.id))

    def test_harbor_remains_open_after_transfer_to_a_civilization_without_a_charter(self):
        city = self.build_harbor()
        self.game = transfer_city_state(self.game, city, self.carthage.owner)
        transferred = next(other for other in self.game.cities if other.id == city.id)
        buildings = [item.building for item in transferred.buildings]
        self.assertIn(self.basic_harbor, buildings)
        self.assertNotIn(self.trade_harbor, buildings)
        routes = HarborMarket(self.game).routes
        self.assertEqual(routes.ports[point(transferred)], self.carthage.owner)
        self.assertNotIn(point(transferred), routes.trade_ports)

    def test_sea_discount_connects_either_end_and_import_uses_the_upgraded_port(self):
        coast = self.ostia
        routes = HarborMarket(self.game).routes
        carrier = coast.owner
        start, end = point(self.carthage), point(coast)
        regular = routes.delivery(carrier, start, end)
        iron = next(i for i, r in enumerate(self.rules.resources) if r.name == 'Iron')
        horses = next(i for i, r in enumerate(self.rules.resources) if r.name == 'Horses')

        def vendor(market, good, quantity=1):
            return next(q for q in market.options(coast, good, 150, quantity,
                                                  sponsor=carrier, venue=coast.id, include_unfunded=True)
                        if q.cargo.entry_port == coast.id and q.cargo.seller is None)

        def peer(market):
            return min((q for q in market.options(coast, horses, 150, sponsor=carrier,
                                                   venue=coast.id, include_unfunded=True)
                        if q.cargo.seller == self.carthage.owner), key=lambda q: q.price.buyer_cost)

        before = HarborMarket(self.game)
        normal_iron, normal_food = vendor(before, iron), vendor(before, None, 3)
        regular_horses = peer(before)
        self.build_harbor()
        upgraded = HarborMarket(self.game)
        forward = upgraded.routes.delivery(carrier, start, end)
        reverse = upgraded.routes.delivery(carrier, end, start)
        self.assertEqual(regular.discounted_water, 0)
        self.assertEqual(regular.water, forward.water)
        self.assertEqual(forward.water, forward.discounted_water)
        self.assertEqual(forward.gold, reverse.gold)
        self.assertEqual(reverse.water, reverse.discounted_water)
        self.assertLess(forward.gold, regular.gold)
        self.assertLess(peer(upgraded).price.buyer_cost, regular_horses.price.buyer_cost)
        self.assertLess(peer(upgraded).price.seller_freight, regular_horses.price.seller_freight)
        self.assertLess(vendor(upgraded, iron).price.buyer_cost, normal_iron.price.buyer_cost)
        self.assertLess(vendor(upgraded, None, 3).price.buyer_cost, normal_food.price.buyer_cost)
        self.assertEqual(upgraded.routes.ports[end], carrier)

    def test_strategic_import_discount_preserves_incentive_to_buy_from_a_local_peer(self):
        city = self.ostia
        iron = next(i for i, resource in enumerate(self.rules.resources) if resource.name == 'Iron')
        market = HarborMarket(self.game)
        demand = market.resource_wanted(city)[iron]

        def prices(exchange, venue):
            offers = exchange.options(city, iron, demand, sponsor=city.owner, venue=venue, include_unfunded=True)
            local = [q for q in offers if q.cargo.market == city.id]
            peer = min((q.price for q in local if q.cargo.seller is not None), key=lambda p: p.buyer_cost)
            imported = next(q.price for q in local if q.cargo.entry_port == city.id)
            return peer, imported

        _, regular = prices(market, city.id)
        self.build_harbor()
        upgraded = HarborMarket(self.game)
        peer, imported = prices(upgraded, city.id)
        self.assertEqual((peer, imported), prices(upgraded, None))
        self.assertGreater(peer.buyer_gain, 0)
        self.assertGreater(peer.seller_gain, 0)
        self.assertGreater(imported.buyer_cost, peer.buyer_cost)
        self.assertLess(imported.buyer_cost, regular.buyer_cost)

    def test_both_upgrades_round_trip_and_paving_has_its_own_map_atlas(self):
        paved = {(14, 12), (16, 12), (18, 12)}
        self.set_tiles(paved, Overlay.COBBLESTONE_ROAD)
        self.build_harbor()
        for site in paved:
            self.game.visibility[self.ostia.owner].known_overlays[site] = Overlay.COBBLESTONE_ROAD
        encoded = dumps(self.controller)
        session = ConsoleSession(loads(encoded))
        game = session.game
        enable_harbor_trade(game)
        self.assertEqual(dumps(session.controller), encoded)
        m = HarborMarket(game)
        self.assertIn(point(self.ostia), m.routes.trade_ports)
        self.assertTrue(all(game.world.tile_at(*site).overlays & Overlay.COBBLESTONE_ROAD for site in paved))
        project = Path(__file__).resolve().parents[1] / 'C7'
        with chdir(project):
            _, strings = render_data(session, 700.0, 100.0, 1.0, 1024.0, 768.0, -1)
        self.assertIn(COBBLESTONE_TEXTURE, strings)
        self.assertTrue((project / 'native/merchant_art/cobblestone.pcx').is_file())
