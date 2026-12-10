from dataclasses import replace
from random import Random
import unittest
from unittest.mock import patch

from civ3_console.harbor_exchange import exchange
from civ3_console.session import ConsoleSession
from openciv3.building_rules import BuildingEffect
from openciv3.cities import CityBuilding
from openciv3.city_economy import CityFood, city_food
from openciv3.city_growth import advance_city_growth_result
from openciv3.diplomacy import Relationship
from openciv3.diplomacy_actions import set_right_of_passage
from openciv3.diplomacy_loans import settle_loans
from openciv3.game_state import GameState
from openciv3.harbor_credit import credit_options, fund_credit
from openciv3.harbor_routes import HarborRoutes
from openciv3.harbor_trade import HarborMarket, clear_harbor_markets, enable_harbor_trade, point
from openciv3.harbor_trade_state import HarborTrade
from openciv3.recurring_deals import DealDirection, DealKind, DealType, RecurringDeal
from openciv3.rules import Resource, ResourceKind, TechnologyEffect, Yield
from openciv3.savegame import dumps, loads
from openciv3.trade_calculator import Freight, SellingCosts, quote_cargo, quote_credit
from openciv3.trade_network import TradeNetwork
from openciv3.trading import TradeDeal, TradeOffer, validate_deal
from openciv3.turn_controller import HumanTurn, TurnController
from openciv3.unit_rules import UnitDomain
from openciv3.world import Overlay

import test_game_state
import test_production_eligibility
from harbor_shop_play import charter_market


def city_chart(*, funded: bool = True, home_market: bool = False) -> GameState:
    definition = test_game_state.GameStateTests().definition()
    assert definition.world is not None
    original = definition.world.cities[0]
    definition.civilizations = (*definition.civilizations[:3], replace(definition.civilizations[3], name='Exchange'))
    definition.world = replace(definition.world, cities=(
        original,
        replace(original, name='Farms', owner=1, x=16, y=10),
        replace(original, name='Exchange', owner=3, x=10, y=14),
    ))
    _, _, building = test_production_eligibility.BuildingEligibilityTests().fixture()
    old = definition.rules
    definition.rules = replace(old, buildings=(
        replace(building, name='Marketplace', effects=BuildingEffect.INCREASES_LUXURY_TRADE, rendered_obsolete_by=-1),
        replace(building, name='Harbor', effects=BuildingEffect.ALLOWS_WATER_TRADE, rendered_obsolete_by=-1),
    ), resources=(Resource('Iron', '', ResourceKind.STRATEGIC, 0, 0, 0, -1, Yield(0, 0, 0)),),
       units=(replace(old.units[0], required_resources=(0,), available_to=(1, 2, 3), prerequisite=-1), *old.units[1:]))
    game = GameState.from_scenario(definition)
    game.cities[0].buildings = [CityBuilding(0, 2), CityBuilding(1, 2)]
    game.cities[2].buildings = [CityBuilding(0, 3)]
    for owner in (1, 2, 3):
        game.players[owner].included = True
        game.players[owner].contacts = {1, 2, 3} - {owner}
        game.players[owner].gold = 150
    # Access to the exchange from the farms runs through the buyer's city.
    set_right_of_passage(game, game.cities[0].owner, game.cities[1].owner, True)
    set_right_of_passage(game, game.cities[0].owner, game.cities[2].owner, True)
    roads = {(12, 10), (14, 10), (16, 10), (18, 10), (10, 12)}
    deposits = {(16, 10), (18, 10)}
    game.ownership.update({tile: 1 for tile in deposits})
    game.world = replace(game.world, tiles=tuple(
        replace(tile, overlays=Overlay.ROAD if (tile.x, tile.y) in roads else Overlay(0),
                resource=0 if (tile.x, tile.y) in deposits else -1,
                base_terrain=11 if (tile.x, tile.y) == (11, 9) else tile.base_terrain)
        for tile in game.world.tiles))
    game.scenario.world = game.world
    game.harbor_trade = HarborTrade(frozenset({3}))
    if home_market:
        charter_market(game, game.cities[0])
    if funded:
        # A mature market test position with recorded prior sales. New games start at zero.
        for city in game.cities:
            for owner in (1, 2, 3):
                game.harbor_trade.sale(owner, city.id, 150)
    return game


class HarborTradeTests(unittest.TestCase):
    def test_prices_include_premium_corruption_and_actual_port_type(self):
        clean = quote_cargo(20, 100, SellingCosts(), Freight(water=12, domestic_ports=2).gold, 0, seller_floor=13, ask=20)
        foreign = quote_cargo(20, 100, SellingCosts(handling=2, corruption=70),
                              Freight(water=12, foreign_ports=2).gold, 0, seller_floor=13, ask=25)
        vendor = quote_cargo(20, 100, SellingCosts(), 0, 0, seller_floor=None, cheapest_peer=44)
        self.assertEqual((clean.freight, foreign.freight, foreign.corruption, foreign.handling), (3, 4, 9, 2))
        self.assertEqual(vendor.buyer_cost, 66)
        self.assertGreater(clean.buyer_gain, foreign.buyer_gain)
        self.assertIsNone(quote_credit(28, 12, 45, 7, 65))

    def test_a_lease_reserves_surplus_and_expires_at_live_production_entry_point(self):
        from openciv3.city_production import advance_unit_production_state

        game = city_chart()
        buyer, seller, _ = game.cities
        desk = HarborMarket(game)
        quotes = desk.options(buyer, 0, 100, sponsor=buyer.owner)
        peer = min((quote for quote in quotes if quote.cargo.seller == seller.owner), key=lambda quote: quote.rank())
        vendor = min((quote for quote in quotes if quote.cargo.seller is None), key=lambda quote: quote.rank())
        self.assertGreater(vendor.price.buyer_cost, peer.price.buyer_cost)
        self.assertGreater(peer.freight.roads, 0)
        desk.settle(peer, lease_starts_next_turn=True)
        self.assertEqual(TradeNetwork(game).resources_available(buyer), {0: 1})
        self.assertEqual(TradeNetwork(game).resources_available(seller), {0: 1})
        self.assertEqual(len(game.harbor_trade.leases), 1)
        buyer.producing_unit = 0
        buyer.producing_building = buyer.producing_inflow = None
        buyer.shields_stored = 200
        _, created = advance_unit_production_state(game, buyer, 0)
        self.assertIsNotNone(created)
        game.turn = 20
        HarborMarket(game).refresh_leases()
        self.assertEqual(TradeNetwork(game).resources_available(buyer), {0: 1})
        game.turn = 21
        HarborMarket(game).refresh_leases()
        self.assertEqual(TradeNetwork(game).resources_available(buyer), {})
        self.assertEqual(TradeNetwork(game).resources_available(seller), {0: 2})
        buyer.shields_stored = 200
        _, blocked = advance_unit_production_state(game, buyer, 0)
        self.assertIsNone(blocked)
        self.assertEqual(buyer.shields_stored, 200)

    def test_market_and_embargo_gates_prevent_bypassing_the_exchange(self):
        game = city_chart()
        buyer, seller, host = game.cities
        buyer.buildings = [CityBuilding(1, buyer.owner)]
        host.buildings = []
        self.assertEqual(HarborMarket(game).options(buyer, 0, 100), [])
        with self.assertRaisesRegex(ValueError, 'Harbor Exchange'):
            validate_deal(game, TradeDeal(buyer.owner, seller.owner, TradeOffer(gold=20), TradeOffer(resources=(0,))))
        buyer.buildings.append(CityBuilding(0, buyer.owner))
        charter_market(game, buyer)
        game.diplomacy.relationships[buyer.owner, host.owner] = Relationship(deals=[
            RecurringDeal(DealType.DIPLOMATIC_AGREEMENT, DealKind.TRADE_EMBARGO,
                          DealDirection.EXCHANGE, against=seller.owner, duration=20),
        ])
        quotes = HarborMarket(game).options(buyer, 0, 100)
        self.assertTrue(quotes)
        self.assertTrue(all(quote.cargo.seller is None for quote in quotes))

    def test_land_trade_needs_the_carriers_passage_and_prices_short_gaps(self):
        game = city_chart(home_market=True)
        buyer, seller, transit = game.cities
        game.ownership.update({point(tile): transit.id for tile in game.world.tiles if 11 <= tile.x <= 13})
        game.diplomacy.experimental = True

        def iron_offer():
            market = HarborMarket(game)
            return min((quote for quote in market.options(buyer, 0, 100, sponsor=buyer.owner, venue=buyer.id)
                        if quote.cargo.seller == seller.owner), key=lambda quote: quote.rank(), default=None)

        def cut_roads(*points):
            game.world = replace(game.world, tiles=tuple(
                replace(tile, overlays=Overlay(0)) if point(tile) in points else tile for tile in game.world.tiles))
            game.scenario.world = game.world

        self.assertIsNone(iron_offer())
        right = RecurringDeal(DealType.DIPLOMATIC_AGREEMENT, DealKind.ACCESS_GRANT,
                              DealDirection.INBOUND, duration=5)
        # A grant in the reverse direction permits the transit owner to travel.
        game.diplomacy.relationships[transit.owner, seller.owner] = Relationship(right_of_passage=True, deals=[right])
        self.assertIsNone(iron_offer())
        game.diplomacy.relationships[seller.owner, transit.owner] = Relationship(right_of_passage=True, deals=[right])
        road = iron_offer()
        self.assertIsNotNone(road)
        self.assertEqual((road.freight.roads, road.freight.off_road), (3, 0))

        cut_roads((12, 10))
        gap = iron_offer()
        self.assertEqual((gap.freight.roads, gap.freight.off_road), (1, 2))
        self.assertEqual(gap.freight.weight - road.freight.weight, 36)
        self.assertGreater(gap.price.buyer_cost, road.price.buyer_cost)
        short_gap = game.world
        cut_roads((14, 10))
        self.assertIsNone(iron_offer())
        game.world = game.scenario.world = short_gap
        HarborMarket(game).settle(iron_offer())
        self.assertEqual(TradeNetwork(game).resources_available(buyer), {0: 1})
        game.turn = right.end
        HarborMarket(game).refresh_leases()
        self.assertFalse(game.harbor_trade.leases)
        self.assertNotIn(0, TradeNetwork(game).resources_available(buyer))
        self.assertIsNone(iron_offer())

    def test_merchant_resale_clears_two_legs_at_its_own_market(self):
        game = city_chart()
        buyer, seller, host = game.cities
        desk = HarborMarket(game)
        quote = min(desk.options(buyer, 0, 100, sponsor=host.owner, broker=True), key=lambda item: item.rank())
        self.assertEqual((quote.cargo.market, quote.cargo.seller, quote.cargo.buyer), (host.id, seller.owner, buyer.owner))
        self.assertGreater(quote.price.broker_gold, 0)
        before = desk.book.balance(host.owner, host.id)
        desk.settle(quote)
        self.assertEqual(desk.book.balance(host.owner, host.id) - before, quote.price.broker_gold + quote.price.market_fee)
        self.assertEqual(game.players[host.owner].gold, 150)

    def test_landlocked_farm_can_feed_a_foreign_harbor_through_a_merchant_market(self):
        game = city_chart()
        buyer, farm, host = game.cities
        buyer.food_stored = city_food(game, buyer).food_box - city_food(game, buyer).surplus - 2
        charter_market(game, buyer)
        supply = CityFood(produced=15, consumed=6, surplus=9, food_box=20, turns=None)
        with patch('openciv3.harbor_trade.city_food', side_effect=lambda state, city, hydro: (
                supply if city.id == farm.id else city_food(state, city, hydro))):
            desk = HarborMarket(game, during_round=True)
            desk.book.food_turn = game.turn
            quote = min((q for q in desk.food_options(buyer, sponsor=buyer.owner)
                         if q.cargo.market == host.id and q.cargo.seller == farm.owner and q.cargo.quantity == 2),
                        key=lambda item: item.rank())
            self.assertEqual(quote.freight.water, 0)
            self.assertGreater(quote.freight.roads, 0)
            desk.settle(quote)
            self.assertEqual(desk.book.food_delta(farm.id, farm.owner, game.turn), -2)
            self.assertEqual(desk.exportable_food(farm), 6)
        _, growth = advance_city_growth_result(game, buyer)
        self.assertEqual(growth, 1)

    def test_brokered_loans_move_equal_principal_and_repay_through_debt_service(self):
        game = city_chart()
        merchant, lender, customer = 2, 1, 3
        game.harbor_trade.merchants = frozenset({merchant})
        charter_market(game, game.cities[0])
        game.players[customer].gold = 10
        desk = HarborMarket(game)
        desk.book.pay(customer, game.cities[0].id, 150)
        with patch.object(desk, 'income', return_value=20):
            quote = credit_options(desk, merchant)[0]
        self.assertEqual((quote.lender, quote.customer), (lender, customer))
        cash = [p.gold for p in game.players]
        fund_credit(desk, quote)
        self.assertEqual(game.players[lender].gold, cash[lender] - quote.price.principal)
        self.assertEqual(game.players[customer].gold, cash[customer])
        self.assertEqual(desk.book.available(customer, quote.venue), quote.price.principal)
        self.assertEqual(game.players[merchant].gold, cash[merchant])
        for turn in range(1, 21):
            game.turn = turn
            game.players[customer].gold += 6
            settle_loans(game)
        self.assertEqual(game.diplomacy.loans, [])
        self.assertEqual(game.players[merchant].gold - cash[merchant], quote.price.margin)

    def test_saved_player_orders_clear_at_harvest_and_remain_editable(self):
        game = city_chart()
        game.harbor_trade.merchants = frozenset({game.human_player})
        buyer = game.cities[0]
        charter_market(game, buyer)
        buyer.food_stored = city_food(game, buyer).food_box - city_food(game, buyer).surplus - 3
        game.players[buyer.owner].has_played_current_turn = False
        controller = TurnController(game, Random(0))
        controller._human_turn = HumanTurn(buyer.owner, game.turn, False)
        session = ConsoleSession(controller)
        view = exchange(session, 'food', buyer.id)
        self.assertTrue(view['editable'])
        quote = view['rows'][0]
        gold = game.players[buyer.owner].gold
        exchange(session, 'food', buyer.id, quote['id'])
        self.assertEqual(game.players[buyer.owner].gold, gold)
        restored = loads(dumps(controller))
        self.assertEqual(restored.game.harbor_trade.orders, game.harbor_trade.orders)
        restored.game.turn += 1
        clear_harbor_markets(restored.game)
        self.assertTrue(restored.game.harbor_trade.food_delta(buyer.id, buyer.owner, restored.game.turn) > 0)
        self.assertFalse(restored.game.harbor_trade.orders)
        self.assertEqual(restored.game.players[buyer.owner].gold, gold)
        self.assertLess(restored.game.harbor_trade.balance(buyer.owner, buyer.id), 150)

    def test_sea_lanes_use_navigation_advances_and_can_be_blockaded(self):
        game = city_chart()
        first, second, _ = game.cities
        second.x, second.y = 13, 7
        second.buildings = [CityBuilding(1, second.owner)]
        game.ownership[13, 7] = second.id
        port_tile = game.world.tile_at(second.x, second.y)
        assert port_tile is not None
        charts = {point(tile): 13 for tile in game.world.neighbors(port_tile)}
        charts.update({(11, 9): 11, (12, 8): 12})
        game.world = replace(game.world, tiles=tuple(
            replace(tile, base_terrain=charts[(tile.x, tile.y)]) if (tile.x, tile.y) in charts else tile
            for tile in game.world.tiles))
        rules = game.scenario.rules
        ship = replace(rules.units[0], domain=UnitDomain.SEA)
        navigation = replace(rules.technologies[0], effects=TechnologyEffect.SEA_TRADE)
        game.scenario.rules = replace(rules, technologies=(navigation, *rules.technologies[1:]), units=(*rules.units, ship))
        known = game.players[first.owner].known_technologies
        known.discard(0)
        self.assertIsNone(HarborRoutes(game).delivery(first.owner, point(second), point(first)))
        known.add(0)
        quote = HarborRoutes(game).delivery(first.owner, point(second), point(first))
        self.assertEqual((quote.water, quote.domestic_ports, quote.foreign_ports), (2, 1, 1))
        from openciv3.city_production import create_city_unit
        blockader = create_city_unit(game, second, len(rules.units))
        blockader.owner = 3
        blockader.x, blockader.y = 12, 8
        game.diplomacy.relationships[first.owner, 3] = Relationship(at_war=True)
        self.assertIsNone(HarborRoutes(game).delivery(first.owner, point(second), point(first)))

    def test_merchant_charters_use_one_eighth_of_active_civilizations_and_include_the_player(self):
        for participants, expected in ((1, 1), (7, 1), (8, 1), (15, 1), (16, 2), (24, 3), (40, 5)):
            with self.subTest(participants=participants):
                game = city_chart()
                game.players[1].included = False
                game.players[3].defeated = True
                human = game.players[game.human_player]
                opponents = range(len(game.players), len(game.players) + participants - 1)
                game.players.extend(replace(human, civilization=owner, human=False) for owner in opponents)
                game.harbor_trade = None
                enable_harbor_trade(game)
                merchants = game.harbor_trade.merchants
                self.assertEqual(len(merchants), expected)
                self.assertIn(human.civilization, merchants)
                self.assertLessEqual(merchants, {human.civilization, *opponents})
                game.harbor_trade.validate(len(game.players), len(game.scenario.rules.resources))

                game.harbor_trade = None
                enable_harbor_trade(game)
                self.assertEqual(game.harbor_trade.merchants, merchants)


if __name__ == '__main__':
    unittest.main()
