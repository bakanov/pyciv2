from dataclasses import replace
import unittest

from openciv3.game_state import GameState
from openciv3.production_eligibility import can_build, select_building
from openciv3.building_rules import BuildingEffect as E
from openciv3.cities import CityBuilding
from openciv3.rules import Resource, ResourceKind, Yield
from openciv3.world import Overlay
import test_game_state
import test_cities


class BuildingEligibilityTests(unittest.TestCase):
    def fixture(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        source = test_cities.CityInitializationTests().definition().rules.buildings[0]
        building = replace(source, effects=E(0), required_advance=-1, rendered_obsolete_by=-1,
            required_government=-1, required_building=-1, number_of_required_buildings=0,
            required_resource1=-1, required_resource2=-1, spaceship_part=-1,
            number_of_armies_required=0, bombard_defense=0)
        game.scenario.rules = replace(game.scenario.rules, buildings=(building,))
        return game, game.cities[0], building

    def test_technology_obsolescence_and_rejected_selection_preserves_target(self):
        game, city, building = self.fixture()
        self.assertTrue(can_build(game, city, 0))
        game.scenario.rules = replace(game.scenario.rules, buildings=(replace(building, required_advance=99, rendered_obsolete_by=100),))
        previous = city.producing_unit
        with self.assertRaises(ValueError):
            select_building(game, city, 0)
        self.assertEqual(city.producing_unit, previous)
        game.players[city.owner].known_technologies.add(99)
        select_building(game, city, 0)
        self.assertEqual(city.producing_building, 0)
        game.players[city.owner].known_technologies.add(100)
        self.assertFalse(can_build(game, city, 0))

    def test_configured_town_requirement_is_independent_of_bombard_defense(self):
        game, city, building = self.fixture()
        rules = game.scenario.rules
        game.scenario.rules = replace(rules,
            buildings=(replace(building, production_requirements=E.TOWNS_ONLY, bombard_defense=0),),
            global_rules=(replace(rules.global_rules[0], maximum_level1_city_size=city.size - 1),))
        self.assertFalse(can_build(game, city, 0))

    def test_wonder_global_and_empire_uniqueness(self):
        game, city, building = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, buildings=(replace(building, effects=E.WONDER),))
        city.select_building(0)
        self.assertTrue(can_build(game, city, 0))
        other = replace(city, id=1, x=14, residents=[], buildings=[])
        game.cities.append(other)
        self.assertFalse(can_build(game, city, 0))
        other.producing_building = None
        game.great_wonders_built.add(0)
        self.assertFalse(can_build(game, city, 0))
        game.scenario.rules = replace(game.scenario.rules, buildings=(replace(building, effects=E.SMALL_WONDER),))
        self.assertTrue(can_build(game, city, 0))
        other.buildings = [CityBuilding(0, city.owner)]
        self.assertFalse(can_build(game, city, 0))

    def test_required_building_and_government(self):
        game, city, building = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, buildings=(building,
            replace(building, required_building=0, required_government=city.owner)))
        self.assertFalse(can_build(game, city, 1))
        city.buildings = [CityBuilding(0, city.owner)]
        game.players[city.owner].government = city.owner
        self.assertTrue(can_build(game, city, 1))
        self.assertFalse(can_build(game, city, 0))

    def test_spaceship_parts_require_an_active_constructed_enabler(self):
        game, city, building = self.fixture()
        enabler = replace(building, effects=E.BUILD_SPACESHIP_PARTS, rendered_obsolete_by=99)
        wonder = replace(building, effects=E.WONDER, gain_in_every_city=0, gain_in_every_city_on_continent=-1)
        part = replace(building, spaceship_part=0)
        game.scenario.rules = replace(game.scenario.rules, buildings=(enabler, wonder, part))
        game.scenario.options = replace(game.scenario.options, victory_flags=0)
        city.buildings = [CityBuilding(1, city.owner), CityBuilding(0, city.owner)]
        self.assertFalse(can_build(game, city, 2))
        game.scenario.options = replace(game.scenario.options, victory_flags=2)
        city.buildings.pop()
        self.assertFalse(can_build(game, city, 2))
        city.buildings.append(CityBuilding(0, city.owner))
        self.assertTrue(can_build(game, city, 2))
        game.players[city.owner].known_technologies.add(99)
        self.assertFalse(can_build(game, city, 2))

    def test_spaceship_quota_counts_completed_and_reserved_parts(self):
        from openciv3.advisor_reports import world_report
        from openciv3.city_production import advance_building_production

        game, city, building = self.fixture()
        rules = game.scenario.rules
        enabler = replace(building, effects=E.BUILD_SPACESHIP_PARTS)
        part = replace(building, name='Thruster', spaceship_part=0)
        game.scenario.rules = replace(rules, buildings=(enabler, part),
                                      global_rules=(replace(rules.global_rules[0], spaceship_parts=(2,)),))
        game.scenario.options = replace(game.scenario.options, victory_flags=2)
        city.buildings = [CityBuilding(0, city.owner), CityBuilding(1, city.owner)]
        other = replace(city, id=100, x=14, residents=[], buildings=[])
        game.cities.append(other)
        self.assertTrue(can_build(game, city, 1))
        other.select_building(1)
        self.assertFalse(can_build(game, city, 1))
        self.assertTrue(can_build(game, other, 1))

        other.select_building(None)
        city.select_building(1)
        city.shields_stored = 1000
        self.assertIsNotNone(advance_building_production(game, city, 0))
        self.assertFalse(can_build(game, other, 1))
        self.assertEqual(world_report(game, city.owner, 'SpaceRaceView'), ('Thruster · 2 / 2',))

    def test_empire_requirement_counts_cities_with_building(self):
        game, city, building = self.fixture()
        wonder = replace(building, effects=E.WONDER, gain_in_every_city=0, gain_in_every_city_on_continent=-1)
        gated = replace(building, required_building=0, number_of_required_buildings=2)
        game.scenario.rules = replace(game.scenario.rules, buildings=(building, wonder, wonder, gated))
        city.buildings = [CityBuilding(1, city.owner), CityBuilding(2, city.owner)]
        self.assertFalse(can_build(game, city, 3))
        game.cities.append(replace(city, id=100, x=14, residents=[], buildings=[]))
        self.assertTrue(can_build(game, city, 3))

    def test_resources_need_connection_and_local_radius_when_required(self):
        game, city, building = self.fixture()
        game.scenario.rules = replace(game.scenario.rules,
            buildings=(replace(building, required_resource1=0, effects=E.GOODS_MUST_BE_IN_CITY_RADIUS),),
            resources=(Resource('Iron', '', ResourceKind.STRATEGIC, 0, 0, 0, -1, Yield(0, 0, 0)),))
        game.world = replace(game.world, tiles=tuple(replace(tile, resource=0 if (tile.x,tile.y)==(12,10) else -1,
            overlays=Overlay(0)) for tile in game.world.tiles))
        self.assertFalse(can_build(game, city, 0))
        game.world = replace(game.world, tiles=tuple(replace(tile, overlays=Overlay.ROAD)
            if (tile.x,tile.y)==(12,10) else tile for tile in game.world.tiles))
        self.assertTrue(can_build(game, city, 0))

    def test_location_population_and_untracked_milestones(self):
        game, city, building = self.fixture()
        for flags in (E.COASTAL_INSTALLATION, E.REQUIRES_ELITE_SHIP, E.REQUIRES_VICTORIOUS_ARMY, E.CENTER_OF_EMPIRE, E.FORBIDDEN_PALACE):
            game.scenario.rules = replace(game.scenario.rules, buildings=(replace(building, effects=flags),))
            self.assertFalse(can_build(game, city, 0), flags)
        game.scenario.rules = replace(game.scenario.rules, buildings=(replace(building, bombard_defense=8),),
            global_rules=(replace(game.scenario.rules.global_rules[0], maximum_level1_city_size=2),))
        self.assertFalse(can_build(game, city, 0))
