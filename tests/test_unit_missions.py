from dataclasses import replace
import unittest
from unittest.mock import patch

from openciv3.unit_missions import SettlerMission, plan_settler, reserved_settlements, assign_escort, clear_unit_missions
from openciv3.city_production import create_city_unit
from openciv3.unit_rules import UnitOrder
import test_city_production


class UnitMissionTests(unittest.TestCase):
    def fixture(self):
        game, city = test_city_production.CityProductionTests().fixture()
        kind = replace(game.scenario.rules.units[0], orders=UnitOrder.BUILD_CITY, defense=2)
        game.scenario.rules = replace(game.scenario.rules, units=(kind,))
        settler = create_city_unit(game, city, 0)
        escort = create_city_unit(game, city, 0)
        return game, settler, escort

    def test_first_settler_plans_in_place_and_reservations_are_owner_specific(self):
        game, settler, other = self.fixture()
        game.cities.clear()
        mission = plan_settler(game, settler)
        self.assertEqual((mission.goal, mission.destination), ('build_city', (10,10)))
        other.owner = 1
        other.settler_mission = SettlerMission('build_city', (2,2))
        self.assertEqual(reserved_settlements(game, settler.owner), frozenset({(10,10)}))
        self.assertEqual(reserved_settlements(game, settler.owner, excluding_unit=settler.id), frozenset())

    def test_no_sites_uses_join_goal_and_keeps_failed_destinations(self):
        game, settler, _ = self.fixture()
        game.visibility[settler.owner].known.clear()
        settler.settler_mission = SettlerMission('build_city', (2,2), excluded={(4,4)})
        mission = plan_settler(game, settler)
        self.assertEqual((mission.goal, mission.destination, mission.excluded), ('join_city', None, {(4,4)}))
        self.assertEqual(reserved_settlements(game, settler.owner), frozenset())

    def test_illegal_start_and_unreachable_preferred_site_are_skipped(self):
        game, settler, _ = self.fixture()
        game.cities[0].owner = 1
        settler.x = 12
        blocked, reachable = (18, 12), (16, 10)
        rules = game.scenario.rules
        impassable = replace(rules.terrains[0], impassable=True)
        game.scenario.rules = replace(rules, terrains=(*rules.terrains, impassable))
        game.world = replace(game.world, tiles=tuple(
            replace(tile, overlay_terrain=len(rules.terrains)) if (tile.x, tile.y) == blocked else tile
            for tile in game.world.tiles))
        knowledge = game.visibility[settler.owner]
        knowledge.observe(game.world, {(tile.x, tile.y) for tile in game.world.tiles})

        with patch("civ3_ai.settler_locations.settlement_scores", return_value={blocked: 100, reachable: 10}):
            mission = plan_settler(game, settler)
        self.assertEqual((mission.goal, mission.destination), ('build_city', reachable))

    def test_reciprocal_escort_assignment_and_cleanup(self):
        game, settler, escort = self.fixture()
        settler.settler_mission = SettlerMission('build_city', (2,2))
        assign_escort(game, settler, escort)
        self.assertEqual((settler.settler_mission.escort, escort.escorting), (escort.id, settler.id))
        with self.assertRaises(ValueError):
            assign_escort(game, settler, escort)
        clear_unit_missions(game, escort)
        self.assertIsNone(settler.settler_mission.escort)
        assign_escort(game, settler, escort)
        clear_unit_missions(game, settler)
        self.assertIsNone(escort.escorting)
        self.assertIsNone(settler.settler_mission)

    def test_foreign_escort_rejected_without_mutating_mission(self):
        game, settler, escort = self.fixture()
        settler.settler_mission = SettlerMission('build_city', (2,2))
        escort.owner = 1
        with self.assertRaises(ValueError):
            assign_escort(game, settler, escort)
        self.assertIsNone(settler.settler_mission.escort)
