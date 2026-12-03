from dataclasses import replace
import unittest

from openciv3.city_roads import connect_city_roads
from openciv3.game_state import GameState
from openciv3.research import acquire_technology_result
from openciv3.rules import Technology, TechnologyEffect, WorkerJob
from openciv3.trade_network import TradeNetwork
from openciv3.world import Overlay
import test_trade_network
import test_game_state


class CityRoadTests(unittest.TestCase):
    def fixture(self):
        game = test_trade_network.TradeNetworkTests().fixture()
        game.scenario.rules = replace(game.scenario.rules, worker_jobs=(
            WorkerJob('Road', '', 1, -1, (), 'BuildRoad'),
            WorkerJob('Rail', '', 1, 99, (), 'BuildRailroad')))
        return game

    def connect(self, game):
        game.world = connect_city_roads(game.world, game.cities, game.players, game.scenario.rules)
        return game.world.tile_at(10, 10).overlays

    def test_isolated_city_does_not_gain_road(self):
        game = self.fixture()
        old = game.world
        self.assertEqual(self.connect(game), Overlay(0))
        self.assertIs(game.world, old)

    def test_adjacent_rail_grants_road_then_rail_after_discovery(self):
        game = self.fixture()
        test_trade_network.TradeNetworkTests().tile(game, (12, 10), overlays=Overlay.RAILROAD)
        original = game.world
        self.assertEqual(self.connect(game), Overlay.ROAD)
        self.assertEqual(original.tile_at(10, 10).overlays, Overlay(0))
        game.players[2].known_technologies.add(99)
        self.assertEqual(self.connect(game), Overlay.RAILROAD)
        self.assertEqual(self.connect(game), Overlay.RAILROAD)

    def test_road_prerequisite_and_missing_job(self):
        game = self.fixture()
        test_trade_network.TradeNetworkTests().tile(game, (12, 10))
        road = replace(game.scenario.rules.worker_jobs[0], prerequisite=77,
                       order='Irrigate', improvement=Overlay.ROAD)
        game.scenario.rules = replace(game.scenario.rules, worker_jobs=(road,))
        self.assertEqual(self.connect(game), Overlay(0))
        game.players[2].known_technologies.add(77)
        self.assertEqual(self.connect(game), Overlay.ROAD)
        game.scenario.rules = replace(game.scenario.rules, worker_jobs=())
        self.assertEqual(self.connect(game), Overlay.ROAD)

    def test_discovery_updates_city_road_and_visible_knowledge(self):
        game = self.fixture()
        city = game.cities[0]
        point = (city.x, city.y)
        road = replace(game.scenario.rules.worker_jobs[0], prerequisite=0)
        advance = Technology('Roadbuilding', '', 10, 0, 0, 0, 0, (), TechnologyEffect(0), 0)
        game.scenario.rules = replace(game.scenario.rules, technologies=(advance,), worker_jobs=(road,))
        test_trade_network.TradeNetworkTests().tile(game, (12, 10))
        player = replace(game.players[city.owner], known_technologies=set())
        game.players[city.owner].known_technologies.clear()
        visible = game.visibility[city.owner]
        visible.observe(game.world, {point})
        hidden = game.visibility[0]
        hidden.reveal(game.world, {point})
        hidden.visible.clear()

        game, player, acquired = acquire_technology_result(game, player, 0)

        self.assertTrue(acquired)
        self.assertIn(0, player.known_technologies)
        self.assertEqual(game.world.tile_at(*point).overlays, Overlay.ROAD)
        self.assertIs(game.scenario.world, game.world)
        self.assertEqual(game.visibility[city.owner].known_overlays[point], Overlay.ROAD)
        self.assertEqual(game.visibility[0].known_overlays[point], Overlay(0))

    def test_city_preserves_prebuilt_rail_without_the_required_advance(self):
        game = self.fixture()
        helper = test_trade_network.TradeNetworkTests()
        helper.tile(game, (10, 10), overlays=Overlay.RAILROAD)
        helper.tile(game, (12, 10), overlays=Overlay.ROAD)
        self.assertNotIn(99, game.players[2].known_technologies)
        self.assertEqual(self.connect(game), Overlay.RAILROAD)

    def test_roadless_city_joins_existing_city_network(self):
        game = self.fixture()
        game.cities.append(replace(game.cities[0], id=1, x=14, y=10))
        test_trade_network.TradeNetworkTests().tile(game, (12, 10), 0)
        self.assertTrue(TradeNetwork(game).connected_to_capital(game.cities[1]))
        self.connect(game)
        network = TradeNetwork(game)
        self.assertTrue(network.connected_to_capital(game.cities[1]))
        self.assertEqual(network.resources_available(game.cities[1]), {0: 1})

    def test_scenario_initialization_connects_before_visibility_snapshot(self):
        definition = test_game_state.GameStateTests().definition()
        definition.rules = replace(definition.rules, worker_jobs=(WorkerJob('Road', '', 1, -1, (), 'BuildRoad'),))
        definition.world = replace(definition.world, tiles=tuple(
            replace(tile, overlays=Overlay.ROAD if (tile.x, tile.y) == (12, 10) else Overlay(0))
            for tile in definition.world.tiles))
        game = GameState.from_scenario(definition)
        self.assertEqual(game.world.tile_at(10, 10).overlays, Overlay.ROAD)
        self.assertEqual(game.visibility[2].known_overlays[(10, 10)], Overlay.ROAD)
        self.assertEqual(definition.world.tile_at(10, 10).overlays, Overlay(0))
        self.assertIs(game.scenario.world, game.world)
