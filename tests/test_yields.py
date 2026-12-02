from dataclasses import replace
from pathlib import Path
import unittest

from openciv3.binary import Record
from openciv3.building_rules import BuildingEffect
from openciv3.cities import Resident
from openciv3.json_rules import decode_rule_catalog, object_field, records
from openciv3.players import initialize_players
from openciv3.rules import Resource, Terrain, Yield
from openciv3.standalone import load_ruleset
from openciv3.world import Overlay
from openciv3.yields import tile_yield
import test_cities
from test_rules import terrain, resource


class YieldTests(unittest.TestCase):
    def fixture(self):
        definition = test_cities.CityInitializationTests().definition()
        player = initialize_players(definition)[2]
        civilization = replace(definition.civilizations[2], traits=())
        base = Terrain.from_record(Record(memoryview(terrain()), "TERR"))
        base = replace(base, yields=Yield(2, 1, 0), irrigation_bonus=1, mining_bonus=1, road_bonus=1)
        government = replace(definition.rules.governments[player.government], tile_penalty=False, trade_bonus=False)
        governments = list(definition.rules.governments)
        governments[player.government] = government
        rules = replace(definition.rules, terrains=(base,) * 14, governments=tuple(governments),
                        resources=(Resource.from_record(Record(memoryview(resource()), "GOOD")),),
                        global_rules=(replace(definition.rules.global_rules[0], maximum_level1_city_size=6, maximum_level2_city_size=12),))
        tile = replace(definition.world.tiles[0], base_terrain=2, overlay_terrain=2,
                       resource=-1, overlays=Overlay(0), bonuses=0, river_connections=0)
        return tile, player, civilization, rules

    def test_golden_age_adds_only_yields_already_produced(self) -> None:
        tile, player, civilization, rules = self.fixture()
        player.golden_age_turns = 1
        self.assertEqual(tile_yield(tile, player, civilization, rules), Yield(2, 2, 0))
        river = replace(tile, river_connections=2)
        self.assertEqual(tile_yield(river, player, civilization, rules), Yield(2, 2, 2))
        player.golden_age_turns = 0
        self.assertEqual(tile_yield(river, player, civilization, rules), Yield(2, 1, 1))

    def test_resource_reveal_and_bonus_grassland(self) -> None:
        tile, player, civilization, rules = self.fixture()
        tile = replace(tile, resource=0, bonuses=1)
        self.assertEqual(tile_yield(tile, player, civilization, rules), Yield(2, 2, 0))
        player.known_technologies.add(2)
        self.assertEqual(tile_yield(tile, player, civilization, rules), Yield(2, 3, 0))

    def test_json_improvements_apply_all_three_yields(self) -> None:
        tile, player, civilization, rules = self.fixture()
        catalog = load_ruleset(Path(__file__).resolve().parents[1] / 'C7')
        improvements = {item['key']: item for item in records(catalog, 'terrainImprovements')}
        object_field(improvements['mine'], 'bonusYields')['grassland'] = {
            'food': 2, 'production': 3, 'commerce': 4,
        }
        object_field(improvements['railroad'], 'bonusYields')['grassland'] = {'food': 1, 'commerce': 2}
        terrains = decode_rule_catalog(catalog).terrains
        rules = replace(rules, terrains=terrains)
        base = tile_yield(tile, player, civilization, rules)
        tile = replace(tile, overlays=Overlay.MINE | Overlay.RAILROAD)

        improved = tile_yield(tile, player, civilization, rules)
        self.assertEqual(improved, Yield(base.food + 3, base.shields + 4, base.commerce + 6))

    def test_road_rail_irrigation_and_mine(self) -> None:
        tile, player, civilization, rules = self.fixture()
        irrigated = replace(tile, overlays=Overlay.IRRIGATION | Overlay.RAILROAD | Overlay.ROAD)
        mined = replace(tile, overlays=Overlay.MINE | Overlay.RAILROAD)
        self.assertEqual(tile_yield(irrigated, player, civilization, rules), Yield(4, 1, 1))
        self.assertEqual(tile_yield(mined, player, civilization, rules), Yield(2, 3, 1))

    def test_city_centers_traits_freshwater_and_government_penalty(self) -> None:
        from openciv3.cities import City
        tile, player, civilization, rules = self.fixture()
        civilization = replace(civilization, traits=("Agricultural", "Industrious", "Commercial", "Seafaring"))
        center = City(0, 2, "Capital", 0, 0, True, False, 0, 0, False, None,
                      residents=[Resident(0, 2, 0) for _ in range(13)])
        governments = list(rules.governments)
        governments[player.government] = replace(governments[player.government], tile_penalty=True)
        rules = replace(rules, governments=tuple(governments))
        self.assertEqual(tile_yield(tile, player, civilization, rules, center=center, freshwater=True, coastal=True), Yield(3, 3, 6))
        self.assertEqual(tile_yield(tile, player, civilization, rules, center=center).food, 2)
        self.assertEqual(tile_yield(tile, player, civilization, rules, center=center, freshwater=True, coastal=True,
                                    apply_tile_penalty=False), Yield(3, 4, 7))

    def test_water_buildings_obsolete_effects_and_trade_bonus(self) -> None:
        tile, player, civilization, rules = self.fixture()
        tile = replace(tile, base_terrain=11, overlay_terrain=11, river_connections=2)
        building = replace(rules.buildings[0], rendered_obsolete_by=5,
                           effects=BuildingEffect.INCREASES_FOOD_IN_WATER | BuildingEffect.INCREASES_SHIELDS_IN_WATER | BuildingEffect.INCREASES_TRADE_IN_WATER)
        governments = list(rules.governments)
        governments[player.government] = replace(governments[player.government], trade_bonus=True)
        rules = replace(rules, governments=tuple(governments))
        self.assertEqual(tile_yield(tile, player, civilization, rules, city_buildings=(building,)), Yield(3, 2, 3))
        configured = replace(building, water_yield_effects=BuildingEffect.INCREASES_SHIELDS_IN_WATER)
        self.assertEqual(tile_yield(tile, player, civilization, rules, city_buildings=(configured,)), Yield(2, 2, 2))
        player.known_technologies.add(5)
        self.assertEqual(tile_yield(tile, player, civilization, rules, city_buildings=(building,)), Yield(2, 1, 2))

    def test_pollution_and_craters_preserve_modifier_order(self) -> None:
        tile, player, civilization, rules = self.fixture()
        self.assertEqual(tile_yield(replace(tile, overlays=Overlay.CRATERS), player, civilization, rules), Yield(1, 1, 0))
        polluted = replace(tile, overlays=Overlay.POLLUTION | Overlay.MINE | Overlay.RAILROAD)
        self.assertEqual(tile_yield(polluted, player, civilization, rules), Yield(0, 1, 0))

    def test_colossus_adds_commerce_only_to_producing_tiles_until_obsolete(self) -> None:
        tile, player, civilization, rules = self.fixture()
        colossus = replace(rules.buildings[0], effects=BuildingEffect.WONDER | BuildingEffect.INCREASED_TRADE,
                           rendered_obsolete_by=5)
        road = replace(tile, overlays=Overlay.ROAD)
        coast = replace(tile, base_terrain=11, overlay_terrain=11, river_connections=2)

        self.assertEqual(tile_yield(tile, player, civilization, rules, city_buildings=(colossus,)).commerce, 0)
        self.assertEqual(tile_yield(road, player, civilization, rules).commerce, 1)
        self.assertEqual(tile_yield(road, player, civilization, rules, city_buildings=(colossus,)).commerce, 2)
        self.assertEqual(tile_yield(coast, player, civilization, rules, city_buildings=(colossus,)).commerce, 2)
        player.known_technologies.add(5)
        self.assertEqual(tile_yield(road, player, civilization, rules, city_buildings=(colossus,)).commerce, 1)

    def test_agricultural_irrigated_desert(self) -> None:
        tile, player, civilization, rules = self.fixture()
        tile = replace(tile, overlay_terrain=0, base_terrain=0, overlays=Overlay.IRRIGATION)
        civilization = replace(civilization, traits=("Agricultural",))
        self.assertEqual(tile_yield(tile, player, civilization, rules).food, 4)
