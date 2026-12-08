from dataclasses import replace
from pathlib import Path
from struct import pack
import unittest

from openciv3.advisor_reports import resource_report
from openciv3.game_state import GameState
from openciv3.building_rules import BuildingEffect
from openciv3.cities import CityBuilding
from openciv3.city_production import create_city_unit
from openciv3.diplomacy import Relationship
from openciv3.recurring_deals import DealDirection, DealKind, DealType, RecurringDeal
from openciv3.rules import Resource, ResourceKind, TechnologyEffect, Yield
from openciv3.trade_network import TradeNetwork
from openciv3.trading import TradeDeal, TradeOffer, execute_deal, propose_resource_trade
from openciv3.unit_rules import UnitDomain
from openciv3.world import Overlay
from openciv3.citizen_moods import recalculate_moods
import test_game_state
import test_production_eligibility


class TradeNetworkTests(unittest.TestCase):
    def fixture(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        game.scenario.rules = replace(game.scenario.rules, resources=(
            Resource('Silks', '', ResourceKind.LUXURY, 0, 0, 0, -1, Yield(0, 0, 0)),
            Resource('Iron', '', ResourceKind.STRATEGIC, 0, 0, 1, 99, Yield(0, 0, 0)),
        ))
        game.world = replace(game.world, tiles=tuple(replace(tile, resource=-1, overlays=Overlay(0)) for tile in game.world.tiles))
        game.ownership = {(tile.x, tile.y): 0 for tile in game.world.tiles}
        return game

    def tile(self, game, point, resource=-1, overlays=Overlay.ROAD):
        game.world = replace(game.world, tiles=tuple(
            replace(tile, resource=resource, overlays=overlays) if (tile.x, tile.y) == point else tile
            for tile in game.world.tiles))

    def test_connected_deposits_count_but_duplicate_luxuries_do_not(self):
        game = self.fixture()
        self.tile(game, (12, 10), 0)
        self.tile(game, (14, 10), 0, Overlay.RAILROAD)
        self.tile(game, (0, 0), 0)
        network = TradeNetwork(game)
        self.assertEqual(network.resources_available(game.cities[0]), {0: 2})
        scoped = TradeNetwork(game, owner=2)
        self.assertEqual(scoped.segments, {2: network.segments[2]})
        original, cached = network.segments[2][0], scoped.segments[2][0]
        self.assertIs(original.tiles, cached.tiles)
        self.assertIsNot(original.resource_counts, cached.resource_counts)
        self.assertEqual(network.luxury_count(game.cities[0]), 1)
        self.assertTrue(network.has_trade_access((10, 10), 2, 0))
        self.assertFalse(network.has_trade_access((0, 0), 2, 0))

    def test_technology_is_filtered_at_query_time(self):
        game = self.fixture()
        self.tile(game, (12, 10), 1)
        network = TradeNetwork(game)
        self.assertEqual(network.resources_available(game.cities[0]), {})
        self.assertFalse(network.has_trade_access((10, 10), 2, 1))
        game.players[2].known_technologies.add(99)
        self.assertEqual(network.resources_available(game.cities[0]), {1: 1})
        self.assertEqual(network.luxury_count(game.cities[0]), 0)

    def test_foreign_and_unowned_deposits_are_excluded(self):
        game = self.fixture()
        game.cities.append(replace(game.cities[0], id=1, owner=1, x=0, y=0))
        self.tile(game, (12, 10), 0)
        self.tile(game, (14, 10), 0)
        self.assertEqual(TradeNetwork(game).resources_available(game.cities[0]), {0: 2})
        game.ownership[(12, 10)] = 1
        del game.ownership[(14, 10)]
        self.assertEqual(TradeNetwork(game).resources_available(game.cities[0]), {})

    def test_scenario_colony_supplies_a_connected_deposit(self):
        game = self.fixture()
        city = game.cities[0]
        point = (12, 10)
        del game.ownership[point]
        self.tile(game, point, 0)
        game.scenario.source = Path('colony.biq')
        game.scenario.scenario = replace(game.scenario.scenario, sections={
            **game.scenario.scenario.sections,
            'CLNY': [memoryview(pack('<6i', 20, 2, city.owner, *point, 0))],
        })
        game.world = replace(game.world, tiles=tuple(
            replace(tile, colony=0) if (tile.x, tile.y) == point else tile for tile in game.world.tiles))
        self.assertEqual(TradeNetwork(game).resources_available(city), {0: 1})
        self.tile(game, point, 0, overlays=Overlay(0))
        self.assertEqual(TradeNetwork(game).resources_available(city), {})

    def test_city_connections_and_rebuild_after_road_removal(self):
        game = self.fixture()
        game.cities.append(replace(game.cities[0], id=1, x=14, y=10))
        for point in ((10, 10), (12, 10), (14, 10)):
            self.tile(game, point)
        self.assertTrue(TradeNetwork(game).connected_to_capital(game.cities[1]))
        self.tile(game, (12, 10), overlays=Overlay(0))
        self.assertFalse(TradeNetwork(game).connected_to_capital(game.cities[1]))

    def test_route_cache_survives_railroad_upgrade_but_tracks_deposits_and_road_loss(self):
        game = self.fixture()
        city = game.cities[0]
        self.tile(game, (12, 10))
        self.tile(game, (14, 10), 0)
        original = TradeNetwork(game, owner=city.owner).segments[city.owner][city.id]
        self.assertEqual(original.resource_counts, {0: 1})

        game.world = replace(game.world)
        unchanged = TradeNetwork(game, owner=city.owner).segments[city.owner][city.id]
        self.assertIs(unchanged.tiles, original.tiles)

        self.tile(game, (12, 10), overlays=Overlay.RAILROAD)
        upgraded = TradeNetwork(game, owner=city.owner).segments[city.owner][city.id]
        self.assertIs(upgraded.tiles, original.tiles)
        self.assertEqual(upgraded.resource_counts, {0: 1})

        self.tile(game, (14, 10), resource=1)
        updated = TradeNetwork(game, owner=city.owner).segments[city.owner][city.id]
        self.assertEqual(updated.resource_counts, {1: 1})

        self.tile(game, (12, 10), overlays=Overlay(0))
        disconnected = TradeNetwork(game, owner=city.owner).segments[city.owner][city.id]
        self.assertNotIn((14, 10), disconnected.tiles)
        self.assertEqual(disconnected.resource_counts, {})

    def test_connections_follow_the_marked_capital_after_relocation(self):
        game = self.fixture()
        first = game.cities[0]
        last = replace(first, id=1, x=14, capital=True)
        first.capital = False
        game.cities.append(last)
        network = TradeNetwork(game)
        self.assertFalse(network.connected_to_capital(first))
        self.assertTrue(network.connected_to_capital(last))

        first.capital, last.capital = True, False
        network = TradeNetwork(game)
        self.assertTrue(network.connected_to_capital(first))
        self.assertFalse(network.connected_to_capital(last))

    def test_cityless_player_has_no_connected_resources(self):
        game = self.fixture()
        network = TradeNetwork(game, owner=1)
        self.assertEqual(network.capital_resources(1), {})
        self.assertFalse(network.has_trade_access((12, 10), 1, 0))

    def test_hostile_territory_interrupts_road_trade(self):
        game = self.fixture()
        city = game.cities[0]
        game.cities.append(replace(city, id=1, owner=1, x=0, y=0))
        self.tile(game, (12, 10))
        self.tile(game, (14, 10), 0)
        game.ownership[12, 10] = 1
        self.assertEqual(TradeNetwork(game).resources_available(city), {0: 1})
        game.diplomacy.relationships[city.owner, 1] = Relationship(at_war=True)
        self.assertEqual(TradeNetwork(game).resources_available(city), {})

    def test_harbor_route_requires_the_water_technology(self):
        game = self.fixture()
        city = game.cities[0]
        other = replace(city, id=1, x=13, y=7, buildings=[CityBuilding(0, city.owner)])
        game.cities.append(other)
        city.buildings = [CityBuilding(0, city.owner)]
        rules = game.scenario.rules
        _, _, building = test_production_eligibility.BuildingEligibilityTests().fixture()
        harbor = replace(building, effects=BuildingEffect.ALLOWS_WATER_TRADE, rendered_obsolete_by=-1)
        sea_trade = replace(rules.technologies[0], effects=TechnologyEffect.SEA_TRADE)
        game.scenario.rules = replace(rules, buildings=(harbor,), technologies=(sea_trade, *rules.technologies[1:]))
        water = {(11, 9): 11, (12, 8): 12}
        game.world = replace(game.world, tiles=tuple(
            replace(tile, base_terrain=water[(tile.x, tile.y)]) if (tile.x, tile.y) in water else tile
            for tile in game.world.tiles))
        game.players[city.owner].known_technologies.discard(0)
        self.assertFalse(TradeNetwork(game).connected_to_capital(other))
        game.players[city.owner].known_technologies.add(0)
        self.assertTrue(TradeNetwork(game).connected_to_capital(other))
        rules = game.scenario.rules
        ship = replace(rules.units[0], domain=UnitDomain.SEA)
        game.scenario.rules = replace(rules, units=(*rules.units, ship))
        blockader = create_city_unit(game, other, len(rules.units))
        blockader.owner = 1
        blockader.x, blockader.y = 12, 8
        game.diplomacy.relationships[city.owner, 1] = Relationship(at_war=True)
        self.assertFalse(TradeNetwork(game).connected_to_capital(other))
        blockader.x, blockader.y = 14, 10
        self.assertTrue(TradeNetwork(game).connected_to_capital(other))
        blockader.x, blockader.y = 12, 8
        self.assertFalse(TradeNetwork(game).connected_to_capital(other))
        airport = replace(harbor, effects=BuildingEffect.ALLOWS_AIR_TRADE)
        game.scenario.rules = replace(game.scenario.rules, buildings=(airport,))
        self.assertTrue(TradeNetwork(game).connected_to_capital(other))

    def test_wonder_granted_airports_connect_cities_until_the_wonder_expires(self):
        game = self.fixture()
        capital = game.cities[0]
        other = replace(capital, id=1, x=14, y=10, capital=False, buildings=[])
        game.cities.append(other)
        game.ownership[other.x, other.y] = other.id
        self.tile(game, (other.x, other.y), resource=0, overlays=Overlay(0))
        _, _, building = test_production_eligibility.BuildingEligibilityTests().fixture()
        airport = replace(building, effects=BuildingEffect.ALLOWS_AIR_TRADE)
        wonder = replace(building, effects=BuildingEffect.WONDER,
                         gain_in_every_city=0, gain_in_every_city_on_continent=-1, rendered_obsolete_by=0)
        game.scenario.rules = replace(game.scenario.rules, buildings=(airport, wonder))
        capital.buildings = [CityBuilding(1, capital.owner)]
        known = game.players[capital.owner].known_technologies
        known.discard(0)

        connected = TradeNetwork(game, owner=capital.owner)
        self.assertTrue(connected.connected_to_capital(other))
        self.assertEqual(connected.resources_available(capital), {0: 1})
        known.add(0)
        disconnected = TradeNetwork(game, owner=capital.owner)
        self.assertFalse(disconnected.connected_to_capital(other))
        self.assertEqual(disconnected.resources_available(capital), {})

    def test_resource_agreement_updates_capital_networks_until_expiry(self):
        game = self.fixture()
        buyer = game.cities[0]
        buyer.capital = True
        seller = replace(buyer, id=1, owner=1, x=4, y=4)
        isolated = replace(buyer, id=2, x=0, y=0, capital=False)
        game.cities.extend((seller, isolated))
        self.tile(game, (6, 4), 0)
        game.ownership[6, 4] = seller.id
        for coord in range(5, 10):
            self.tile(game, (coord, coord))
        deal = RecurringDeal(DealType.LUXURY, DealKind.LUXURY_PER_TURN, DealDirection.INBOUND,
                             resource='Silks', duration=2)
        game.diplomacy.relationships[buyer.owner, seller.owner] = Relationship(deals=[deal])
        game.diplomacy.relationships[seller.owner, buyer.owner] = Relationship(deals=[deal.counterpart()])

        self.assertEqual(TradeNetwork(game, owner=buyer.owner).luxury_count(buyer), 1)
        self.assertEqual(TradeNetwork(game).delivery_status(buyer.owner, seller.owner, deal), 'Delivering')
        self.assertEqual(TradeNetwork(game).luxury_count(isolated), 0)
        self.assertEqual(TradeNetwork(game, owner=seller.owner).luxury_count(seller), 0)
        buyer.capital = seller.capital = False
        fallback = TradeNetwork(game, owner=buyer.owner)
        self.assertTrue(fallback.connected_to_capital(buyer))
        self.assertFalse(fallback.connected_to_capital(isolated))
        self.assertEqual(fallback.delivery_status(buyer.owner, seller.owner, deal), 'Delivering')
        self.assertEqual(fallback.capital_resources(buyer.owner), {0: 1})
        self.assertEqual(resource_report(game, buyer.owner)[0].connected, 1)
        embargo = RecurringDeal(DealType.EMBARGO, DealKind.TRADE_EMBARGO, DealDirection.EXCHANGE,
                                duration=1, against=buyer.owner)
        game.players[3].included = True
        game.diplomacy.relationships[3, seller.owner] = Relationship(deals=[embargo])
        network = TradeNetwork(game)
        self.assertEqual(network.luxury_count(buyer), 0)
        self.assertEqual(network.luxury_count(seller), 1)
        self.assertEqual(network.delivery_status(buyer.owner, seller.owner, deal), 'Trade embargo')
        offer = TradeDeal(seller.owner, buyer.owner, TradeOffer(resources=(0,)), TradeOffer())
        with self.assertRaisesRegex(ValueError, 'Trade embargo'):
            execute_deal(game, offer)
        game.turn = 1
        self.assertEqual(TradeNetwork(game).luxury_count(buyer), 1)

        self.tile(game, (7, 7), overlays=Overlay(0))
        self.assertEqual(TradeNetwork(game).luxury_count(buyer), 0)
        self.assertEqual(TradeNetwork(game).delivery_status(buyer.owner, seller.owner, deal), 'Route interrupted')
        self.assertEqual(TradeNetwork(game).luxury_count(seller), 1)
        self.tile(game, (7, 7))
        self.assertEqual(TradeNetwork(game).luxury_count(buyer), 1)
        second_buyer = replace(buyer, id=3, owner=3, x=8, y=8)
        game.players[3].included = True
        game.cities.append(second_buyer)
        game.ownership[8, 8] = second_buyer.id
        game.diplomacy.relationships[second_buyer.owner, seller.owner] = Relationship(deals=[deal])
        self.assertEqual(TradeNetwork(game, owner=second_buyer.owner).luxury_count(second_buyer), 0)
        self.tile(game, (6, 4), resource=-1)
        self.assertEqual(TradeNetwork(game, owner=buyer.owner).luxury_count(buyer), 0)
        self.assertEqual(TradeNetwork(game).delivery_status(buyer.owner, seller.owner, deal), 'Supply unavailable')
        self.tile(game, (6, 4), resource=0)
        game.turn = 2
        self.assertEqual(TradeNetwork(game).luxury_count(buyer), 0)
        self.assertEqual(TradeNetwork(game).delivery_status(buyer.owner, seller.owner, deal), 'Expired')
        self.assertEqual(TradeNetwork(game).luxury_count(seller), 1)
        membership = game.diplomacy.membership
        game.diplomacy.membership = {**membership, buyer.owner: 1, seller.owner: 1}
        allied = TradeNetwork(game, owner=buyer.owner)
        self.assertEqual(allied.luxury_count(buyer), 1)
        self.assertEqual(allied.delivery_status(buyer.owner, seller.owner, deal), 'Delivering')
        game.diplomacy.membership = membership
        offer = TradeDeal(seller.owner, buyer.owner, TradeOffer(resources=(0,)), TradeOffer())
        with self.assertRaisesRegex(ValueError, 'surplus'):
            execute_deal(game, offer)
        self.tile(game, (5, 3), resource=0)
        game.ownership[5, 3] = seller.id
        # A surplus at only one capital cannot be traded back to its owner.
        with self.assertRaisesRegex(ValueError, 'surplus'):
            execute_deal(game, replace(offer, receives=TradeOffer(resources=(0,))))
        game.players[buyer.owner].gold = 1400
        game.players[seller.owner].gold = 1000
        marked_up = TradeDeal(buyer.owner, seller.owner, TradeOffer(1400), TradeOffer(1000, resources=(0,)))
        with self.assertRaisesRegex(ValueError, 'too one-sided'):
            execute_deal(game, marked_up)
        self.assertEqual((game.players[buyer.owner].gold, game.players[seller.owner].gold), (1400, 1000))
        game.players[buyer.owner].gold = 40
        proposal = propose_resource_trade(game, buyer.owner, seller.owner)
        self.assertEqual(proposal, TradeDeal(buyer.owner, seller.owner, TradeOffer(gold=40), offer.gives))
        execute_deal(game, proposal)
        self.assertEqual(game.players[buyer.owner].gold, 0)
        self.assertEqual(TradeNetwork(game).luxury_count(buyer), 1)
        self.assertEqual(TradeNetwork(game).luxury_count(seller), 1)
        newest = game.diplomacy.relationships[seller.owner, buyer.owner].deals[-1]
        self.assertEqual((newest.resource, newest.start, newest.duration), ('Silks', 2, 20))
        with self.assertRaisesRegex(ValueError, 'surplus'):
            execute_deal(game, offer)

    def test_wrapped_road_connection(self):
        game = self.fixture()
        game.cities[0].x = 0
        game.world = replace(game.world, wrap_x=True)
        self.tile(game, (18, 10), 0)
        self.assertEqual(TradeNetwork(game).resources_available(game.cities[0]), {0: 1})

    def test_roads_connect_bare_city_centers_in_either_city_order(self):
        game = self.fixture()
        first = game.cities[0]
        second = replace(first, id=1, x=14)
        game.cities.append(second)
        game.ownership[14, 10] = second.id
        self.tile(game, (12, 10))
        self.tile(game, (14, 10), 0, Overlay(0))
        for order in ([first, second], [second, first]):
            game.cities = order
            network = TradeNetwork(game)
            self.assertEqual(network.resources_available(first), {0: 1})
            self.assertEqual(network.resources_available(second), {0: 1})
        self.tile(game, (12, 10), overlays=Overlay(0))
        self.assertEqual(TradeNetwork(game).resources_available(first), {})

    def test_moods_use_network_luxuries_by_default(self):
        game = self.fixture()
        self.tile(game, (12, 10), 0)
        city = game.cities[0]
        recalculate_moods(game, city, 0, 1)
        expected = [resident.mood for resident in city.residents]
        recalculate_moods(game, city, 0)
        self.assertEqual([resident.mood for resident in city.residents], expected)
