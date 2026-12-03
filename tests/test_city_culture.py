from dataclasses import replace
import unittest

from openciv3.city_culture import advance_city_culture
from openciv3.cities import CityBuilding, Resident
from openciv3.building_rules import BuildingEffect
from openciv3.game_state import GameState
from openciv3.rules import Resource, ResourceKind, WorkerJob, Yield
from openciv3.trade_network import TradeNetwork
from openciv3.world import Overlay
import test_game_state
import test_cities


class CityCultureTests(unittest.TestCase):
    def fixture(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        city = game.cities[0]
        source = test_cities.CityInitializationTests().definition().rules.buildings[0]
        game.scenario.rules = replace(game.scenario.rules, buildings=(replace(source, culture=1,
            effects=BuildingEffect(0), gain_in_every_city=-1, gain_in_every_city_on_continent=-1),))
        city.buildings = [CityBuilding(0, city.owner, 0)]
        city.culture = {city.owner: 0}
        game.year = 0
        return game, city

    def test_culture_age_multiplier_and_base_building_history(self):
        game, city = self.fixture()
        game.year = 1000
        city.culture[1] = 37
        self.assertFalse(advance_city_culture(game, city))
        self.assertEqual(city.culture, {city.owner: 2, 1: 37})
        self.assertEqual(city.buildings[0].total_culture, 1)

    def test_expansion_destroys_rival_installations_but_preserves_roads(self):
        for installation in (Overlay.OUTPOST, Overlay.RADAR_TOWER):
            with self.subTest(installation=installation):
                game, city = self.fixture()
                city.culture[city.owner] = 9
                point = (12, 8)
                rival = 1 if city.owner != 1 else 2
                game.world = replace(game.world, tiles=tuple(
                    replace(tile, overlays=Overlay.ROAD | installation, installation_owner=rival)
                    if (tile.x, tile.y) == point else tile for tile in game.world.tiles))
                game.scenario.world = game.world
                self.assertNotIn(point, game.ownership)
                self.assertTrue(advance_city_culture(game, city))
                tile = game.world.tile_at(*point)
                self.assertEqual(game.ownership[point], city.id)
                self.assertEqual(tile.overlays, Overlay.ROAD)
                self.assertIsNone(tile.installation_owner)
                self.assertIs(game.scenario.world, game.world)

    def test_airfield_capture_requires_its_build_technology(self):
        for knows_technology in (False, True):
            with self.subTest(knows_technology=knows_technology):
                game, city = self.fixture()
                point = (12, 8)
                city.culture[city.owner] = 9
                rival = 1 if city.owner != 1 else 2
                game.scenario.rules = replace(game.scenario.rules, worker_jobs=(
                    WorkerJob('Airfield', '', 1, 0, (), 'Build Airfield'),))
                game.players[city.owner].known_technologies.discard(0)
                if knows_technology:
                    game.players[city.owner].known_technologies.add(0)
                game.world = replace(game.world, tiles=tuple(
                    replace(tile, overlays=Overlay.ROAD | Overlay.AIRFIELD, installation_owner=rival)
                    if (tile.x, tile.y) == point else tile for tile in game.world.tiles))
                game.scenario.world = game.world
                self.assertTrue(advance_city_culture(game, city))
                tile = game.world.tile_at(*point)
                expected = Overlay.ROAD | Overlay.AIRFIELD if knows_technology else Overlay.ROAD
                self.assertEqual(tile.overlays, expected)
                self.assertEqual(tile.installation_owner, city.owner if knows_technology else None)

    def test_expansion_updates_ownership_visibility_and_resource_access(self):
        game, city = self.fixture()
        city.culture[city.owner] = 9
        point = (12, 8)
        game.scenario.rules = replace(game.scenario.rules,
            resources=(Resource('Silks', '', ResourceKind.LUXURY, 0, 0, 0, -1, Yield(0, 0, 0)),))
        game.world = replace(game.world, tiles=tuple(replace(tile, resource=0 if (tile.x, tile.y) == point else -1,
            overlays=Overlay.ROAD if (tile.x, tile.y) in (point, (12, 10)) else Overlay(0)) for tile in game.world.tiles))
        game.scenario.world = game.world
        self.assertNotIn(point, game.ownership)
        self.assertEqual(TradeNetwork(game).resources_available(city), {})
        self.assertTrue(advance_city_culture(game, city))
        self.assertEqual(game.ownership[point], city.id)
        self.assertIn(point, game.visibility[city.owner].visible)
        self.assertEqual(TradeNetwork(game).resources_available(city), {0: 1})
        game.validate()

    def test_no_expansion_preserves_ownership_snapshot(self):
        game, city = self.fixture()
        before = game.ownership
        self.assertFalse(advance_city_culture(game, city))
        self.assertIs(game.ownership, before)

    def test_expansion_reassigns_a_worker_displaced_by_a_rival_city(self):
        game, city = self.fixture()
        contested = (12, 10)
        worker = next(index for index, resident in enumerate(city.residents) if resident.tile_worked == contested)
        rival = replace(city, id=1, owner=1, x=14, capital=False, culture={1: 9},
                        residents=[Resident(0, 1, 1)], buildings=[CityBuilding(0, 1, 0)])
        game.cities.append(rival)
        self.assertEqual(game.ownership[contested], city.id)
        unaffected = [resident.tile_worked for index, resident in enumerate(city.residents) if index != worker]

        self.assertTrue(advance_city_culture(game, rival))

        self.assertEqual(game.ownership[contested], rival.id)
        updated = game.cities[0].residents
        reassigned = updated[worker].tile_worked
        self.assertIsNotNone(reassigned)
        self.assertNotEqual(reassigned, contested)
        self.assertEqual(game.ownership[reassigned], city.id)
        self.assertEqual([resident.tile_worked for index, resident in enumerate(updated) if index != worker],
                         unaffected)

    def test_virtual_wonder_grant_adds_culture_without_constructing_building(self):
        game, city = self.fixture()
        building = game.scenario.rules.buildings[0]
        wonder = replace(building, culture=0, effects=BuildingEffect.WONDER, gain_in_every_city=0,
                         rendered_obsolete_by=99)
        game.scenario.rules = replace(game.scenario.rules, buildings=(building, wonder))
        city.buildings = [CityBuilding(1, city.owner, 0)]
        advance_city_culture(game, city)
        self.assertEqual(city.culture[city.owner], 1)
        self.assertEqual([item.building for item in city.buildings], [1])
        self.assertEqual(city.buildings[0].total_culture, 0)
