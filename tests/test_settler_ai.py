from dataclasses import replace
from random import Random
import unittest

from civ3_ai.settler_ai import advance_settler, recruit_escort, play_escort, next_city_name, SettlerStatus as S
from openciv3.city_production import create_city_unit
from openciv3.unit_missions import SettlerMission
from openciv3.unit_rules import UnitOrder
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
