from dataclasses import replace
from random import Random
import unittest
from unittest.mock import patch

from civ3_ai.settler_ai import advance_settler, recruit_escort, play_escort, play_escort_state, next_city_name, SettlerStatus as S
from openciv3.city_production import create_city_unit
from openciv3.unit_missions import SettlerMission
from openciv3.unit_rules import UnitAbility, UnitOrder
from openciv3.world import Overlay
import test_city_founding
import test_pathfinding


class SettlerAITests(unittest.TestCase):
    def fixture(self):
        game, settler = test_city_founding.CityFoundingTests().fixture()
        game.scenario.rules = replace(game.scenario.rules,terrains=tuple(
            replace(terrain,movement_cost=1) for terrain in game.scenario.rules.terrains))
        game.world = replace(game.world,tiles=tuple(replace(tile,overlays=0) for tile in game.world.tiles))
        game.scenario.world = game.world
        civilizations = list(game.scenario.civilizations)
        civilizations[settler.owner] = replace(civilizations[settler.owner],city_names=('Alpha','Beta'))
        game.scenario.civilizations = tuple(civilizations)
        return game,settler

    def escort(self,game,settler):
        game.scenario.rules = replace(game.scenario.rules,units=(replace(game.scenario.rules.units[0],defense=2),))
        escort = replace(settler,id=game.allocate_unit_id(),settler_mission=None)
        game.units.append(escort)
        self.assertIs(recruit_escort(game,escort),settler)
        return escort

    def test_first_settler_founds_without_escort(self):
        game,settler = self.fixture()
        result = advance_settler(game,settler,rng=Random(0))
        self.assertEqual(result.status,S.FOUNDED)
        self.assertEqual(game.cities[0].name,'Alpha')
        self.assertNotIn(settler,game.units)
        game.validate()

    def test_waits_for_escort_then_moves_and_escort_catches_up(self):
        game,settler = self.fixture()
        settler.settler_mission = SettlerMission('build_city',(16,10))
        self.assertEqual(advance_settler(game,settler,rng=Random(0)).status,S.WAITING)
        self.assertEqual(settler.movement_remaining,0)
        escort = self.escort(game,settler)
        settler.movement_remaining = escort.movement_remaining = 1
        moves = play_escort(game,escort,rng=Random(0))
        self.assertTrue(moves)
        self.assertEqual((escort.x,escort.y),(settler.x,settler.y))
        self.assertNotEqual((settler.x,settler.y),(10,10))
        self.assertEqual(escort.movement_remaining,0)
        game.validate()

    def test_founding_detaches_escort(self):
        game,settler = self.fixture()
        settler.settler_mission = SettlerMission('build_city',(settler.x,settler.y))
        escort = self.escort(game,settler)
        play_escort(game,escort,rng=Random(0))
        self.assertEqual(len(game.cities),1)
        self.assertIsNone(escort.escorting)
        self.assertNotIn(settler,game.units)

    def test_settler_and_escort_take_three_road_steps_and_report_both_units(self):
        game, settler = self.fixture()
        game.world = replace(game.world, tiles=tuple(
            replace(tile, overlays=Overlay.ROAD, river_connections=0) for tile in game.world.tiles))
        game.scenario.world = game.world
        game.visibility[settler.owner].reveal(game.world, {(tile.x, tile.y) for tile in game.world.tiles})
        settler.settler_mission = SettlerMission('build_city', (16, 10))
        escort = self.escort(game, settler)
        settler.movement_remaining = escort.movement_remaining = 1.0

        moves = play_escort(game, escort, rng=Random(0))

        self.assertEqual(len(moves), 6)
        self.assertEqual([move.move_replay.unit.id for move in moves], [settler.id] * 3 + [escort.id] * 3)
        for unit in (settler, escort):
            self.assertEqual((unit.x, unit.y), (16, 10))
            self.assertEqual((unit.previous_x, unit.previous_y), (14, 10))
            self.assertAlmostEqual(unit.movement_remaining, 0)
        game.validate()

    def test_robust_settler_keeps_pace_with_a_slow_escort(self):
        game, settler = self.fixture()
        game.world = replace(game.world, tiles=tuple(
            replace(tile, overlays=Overlay.ROAD, river_connections=0) for tile in game.world.tiles))
        game.scenario.world = game.world
        game.visibility[settler.owner].reveal(game.world, {(tile.x, tile.y) for tile in game.world.tiles})
        settler.settler_mission = SettlerMission('build_city', (16, 10))
        escort = self.escort(game, settler)
        settler.movement_remaining = 1.0
        escort.movement_remaining = 0.2

        game, escort, settler, moves = play_escort_state(game, escort, rng=Random(0), recovery=True)

        self.assertEqual([move.move_replay.unit.id for move in moves], [escort.id, settler.id])
        self.assertEqual((settler.x, settler.y), (escort.x, escort.y))
        self.assertEqual(advance_settler(game, settler, rng=Random(0), recovery=True).status, S.WAITING)
        self.assertEqual((settler.x, settler.y), (escort.x, escort.y))

    def test_immobile_escort_is_rejected_and_old_assignment_is_cleared(self):
        game, settler = self.fixture()
        settler.settler_mission = SettlerMission('build_city', (16, 10))
        rules = game.scenario.rules
        prototype = replace(rules.units[0], defense=2, abilities=UnitAbility.IMMOBILE)
        game.scenario.rules = replace(rules, units=(*rules.units, prototype))
        guard = replace(settler, id=game.allocate_unit_id(), prototype=len(rules.units), settler_mission=None)
        game.units.append(guard)

        self.assertIsNone(recruit_escort(game, guard))
        settler.settler_mission.escort = guard.id
        guard.escorting = settler.id

        self.assertEqual(advance_settler(game, settler, rng=Random(0)).status, S.REPLAN)
        self.assertIsNone(settler.settler_mission)
        self.assertIsNone(guard.escorting)
        self.assertEqual((settler.x, settler.y), (guard.x, guard.y))

    def test_unreachable_destination_is_excluded_and_turn_ends(self):
        game,settler = self.fixture()
        settler.settler_mission = SettlerMission('build_city',(16,10))
        self.escort(game,settler)
        terrains = game.scenario.rules.terrains
        game.scenario.rules = replace(game.scenario.rules,terrains=terrains+(replace(terrains[0],impassable=True),))
        test_pathfinding.PathfindingTests().change(game,(16,10),overlay_terrain=len(terrains))
        game.visibility[settler.owner].reveal(game.world, {(16, 10)})
        result = advance_settler(game,settler,rng=Random(0))
        self.assertEqual(result.status,S.RETARGETED)
        self.assertIn((16,10),settler.settler_mission.excluded)
        self.assertNotEqual(settler.settler_mission.destination,(16,10))
        self.assertEqual(settler.movement_remaining,0)

    def test_settler_reuses_route_and_repairs_a_blocked_intermediate_step(self):
        game, settler = self.fixture()
        destination = (16, 10)
        settler.settler_mission = SettlerMission('build_city', destination,
                                               remaining_steps=((12, 10), (14, 10), destination))
        self.escort(game, settler)
        with patch('civ3_ai.movement.find_path', side_effect=AssertionError('The next step was already planned')):
            self.assertEqual(advance_settler(game, settler, rng=Random(0)).status, S.MOVED)
        self.assertEqual(settler.settler_mission.remaining_steps, ((14, 10), destination))

        rules = game.scenario.rules
        game.scenario.rules = replace(rules, terrains=(*rules.terrains, replace(rules.terrains[0], impassable=True)))
        test_pathfinding.PathfindingTests().change(game, (14, 10), overlay_terrain=len(rules.terrains))
        settler.movement_remaining = 1
        self.assertEqual(advance_settler(game, settler, rng=Random(0)).status, S.MOVED)
        self.assertNotEqual((settler.x, settler.y), (14, 10))
        self.assertEqual(settler.settler_mission.remaining_steps[-1], destination)
        self.assertFalse(settler.settler_mission.excluded)

    def test_surplus_settler_moves_to_city_and_joins_it(self):
        game, founder = self.fixture()
        rng = Random(0)
        advance_settler(game, founder, rng=rng)
        city = game.cities[0]
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, units=(
            replace(rules.units[0], orders=UnitOrder.JOIN_CITY, population_cost=2),
        ))
        settler = create_city_unit(game, city, 0)
        settler.x += 2
        settler.movement_remaining = 1
        settler.settler_mission = SettlerMission('join_city', None)
        size = city.size

        self.assertEqual(advance_settler(game, settler, rng=rng).status, S.MOVED)
        self.assertEqual((settler.x, settler.y), (city.x, city.y))
        self.assertEqual(city.size, size)
        settler.movement_remaining = 1
        result = advance_settler(game, settler, rng=rng)
        self.assertEqual(result.status, S.REMOVED)
        self.assertEqual(result.city, city.id)
        self.assertEqual(city.size, size + 2)
        self.assertNotIn(settler, game.units)
        game.validate()

    def test_surplus_settler_uses_existing_removal_fallback(self):
        game,settler = self.fixture()
        settler.settler_mission = SettlerMission('join_city',None)
        self.assertEqual(advance_settler(game,settler,rng=Random(0)).status,S.REMOVED)
        self.assertNotIn(settler,game.units)

    def test_city_names_cycle_and_only_check_own_cities(self):
        game,settler = self.fixture()
        advance_settler(game,settler,rng=Random(0))
        city = game.cities[0]
        self.assertEqual(next_city_name(game,city.owner),'Beta')
        for name in ('Beta','New Alpha','New Beta','Alpha 2','Beta 2'):
            game.cities.append(replace(city,id=game.allocate_city_id(),name=name))
        self.assertEqual(next_city_name(game,city.owner),'New Alpha 2')
