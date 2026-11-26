from dataclasses import replace
from random import Random
import unittest

from civ3_ai.civilization_ai import CivilizationAI, MissionTask
from civ3_ai.defender_ai import DefensePlan
from civ3_ai.combat_ai import CombatPlan
from openciv3.diplomacy import Relationship
from openciv3.unit_missions import SettlerMission
from openciv3.unit_rules import UnitDomain, UnitOrder, UnitStrategy
from openciv3.world import Overlay
from openciv3.unit_movement import MoveStatus
import test_settler_ai
import test_worker_ai
import test_combat
import test_combat_ai
import test_pathfinding


class CivilizationAITests(unittest.TestCase):
    def test_aircraft_only_bombs_visible_enemies_at_war(self):
        for visible, war in ((True, True), (True, False), (False, True)):
            with self.subTest(visible=visible, war=war):
                game, aircraft, defender = test_combat_ai.CombatAITests().fixture()
                rules = game.scenario.rules
                bomber = replace(rules.units[0], domain=UnitDomain.AIR, orders=UnitOrder.BOMBING,
                                 bombard_strength=10, operational_range=4, rate_of_fire=1)
                game.scenario.rules = replace(rules, units=(bomber, rules.units[1]))
                aircraft.fortified = True
                game.diplomacy.relationships[aircraft.owner, defender.owner].at_war = war
                sight = game.visibility[aircraft.owner].visible
                point = (defender.x, defender.y)
                if visible:
                    sight.add(point)
                else:
                    sight.discard(point)
                hit_points = defender.hit_points

                report, = CivilizationAI().play_movement(game, aircraft.owner, rng=test_combat.FixedRandom([0]))

                self.assertEqual(report.bombing is not None, visible and war)
                self.assertEqual(defender.hit_points, hit_points - int(visible and war))
                self.assertEqual((aircraft.x, aircraft.y, aircraft.movement_remaining), (10, 10, 0))

    def test_bomber_rebases_when_a_friendly_city_puts_enemy_in_range(self):
        game, aircraft, defender = test_combat_ai.CombatAITests().fixture()
        rules = game.scenario.rules
        bomber = replace(rules.units[0], domain=UnitDomain.AIR, orders=UnitOrder.BOMBING | UnitOrder.REBASE,
                         bombard_strength=10, operational_range=1, rate_of_fire=1)
        game.scenario.rules = replace(rules, units=(bomber, rules.units[1]))
        defender.x, defender.y = 16, 10
        game.visibility[aircraft.owner].visible.add((16, 10))
        game.cities.append(replace(game.cities[0], id=2, owner=aircraft.owner, name='Forward Base', x=14, y=10))
        ai = CivilizationAI()

        report, = ai.play_movement(game, aircraft.owner, rng=test_combat.FixedRandom([]))

        self.assertEqual(report.rebase.name, 'Forward Base')
        self.assertIsNone(report.bombing)
        self.assertEqual((aircraft.x, aircraft.y, aircraft.movement_remaining), (14, 10, 0))
        game.players[aircraft.owner].has_played_current_turn = False
        aircraft.movement_remaining = 1
        report, = ai.play_movement(game, aircraft.owner, rng=test_combat.FixedRandom([0]))
        self.assertEqual(report.bombing.hits, 1)

    def test_settler_founds_city_and_phase_finishes_once(self):
        game,unit = test_settler_ai.SettlerAITests().fixture()
        game.players[unit.owner].human = False
        ai = CivilizationAI()
        reports = ai.play_movement(game,unit.owner,rng=Random(0))
        self.assertEqual(len(game.cities),1)
        self.assertNotIn(unit,game.units)
        self.assertEqual(reports[0].unit,unit.id)
        self.assertTrue(game.players[unit.owner].has_played_current_turn)
        with self.assertRaisesRegex(ValueError,'already ended'):
            ai.play_movement(game,unit.owner,rng=Random(0))

    def test_settler_can_recruit_an_escort_during_war(self):
        game, settler = test_settler_ai.SettlerAITests().fixture()
        game.players[settler.owner].human = False
        settler.settler_mission = SettlerMission('build_city', (16, 10))
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, units=(replace(rules.units[0], defense=2, orders=UnitOrder(0)),))
        escort = replace(settler, id=game.allocate_unit_id(), settler_mission=None)
        game.units.append(escort)
        game.diplomacy.relationships[settler.owner, 1] = Relationship(at_war=True)

        self.assertIs(CivilizationAI().choose_plan(game, escort), MissionTask.ESCORT)
        self.assertEqual(settler.settler_mission.escort, escort.id)
        self.assertEqual(escort.escorting, settler.id)

    def test_worker_starts_job_and_end_phase_contributes_work(self):
        game,unit = test_worker_ai.WorkerAITests().fixture()
        game.players[unit.owner].human = False
        source = game.scenario.rules.units[0]
        kind = replace(source, strategies=source.strategies | UnitStrategy.TERRAFORM,
                       orders=source.orders & ~(UnitOrder.AUTOMATE | UnitOrder.BUILD_CITY))
        game.scenario.rules = replace(game.scenario.rules,units=(kind,))
        game.cities[0].residents[0].tile_worked = (12,10)
        ai = CivilizationAI()
        ai.play_movement(game,unit.owner,rng=Random(0))
        self.assertIsNotNone(unit.worker_job)
        self.assertGreater(unit.worker_progress,0)
        self.assertIn(unit.id,ai.plans)

    def test_only_city_defender_stays_put(self):
        game,unit,enemy = test_combat_ai.CombatAITests().fixture()
        game.scenario.rules = replace(game.scenario.rules,units=tuple(replace(kind,orders=UnitOrder(0)) for kind in game.scenario.rules.units))
        ai = CivilizationAI()
        self.assertIsInstance(ai.choose_plan(game,unit),DefensePlan)
        ai.play_movement(game,unit.owner,rng=Random(0))
        self.assertTrue(unit.fortified)
        self.assertEqual((unit.x,unit.y),(10,10))

    def test_nearby_camp_is_cleared_by_combat_plan(self):
        game,unit,enemy = test_combat_ai.CombatAITests().fixture()
        game.units.remove(enemy)
        game.scenario.rules = replace(game.scenario.rules,units=tuple(replace(kind,orders=UnitOrder(0)) for kind in game.scenario.rules.units))
        unit.x,unit.y = 12,10
        test_pathfinding.PathfindingTests().change(game,(14,10),overlays=Overlay.BARBARIAN_CAMP)
        ai = CivilizationAI()
        self.assertIsInstance(ai.choose_plan(game,unit),CombatPlan)
        report = ai.play_movement(game,unit.owner,rng=Random(0))[0]
        self.assertTrue(any(move.camp_gold == 25 for move in report.moves))
        self.assertFalse(game.world.tile_at(14,10).overlays & Overlay.BARBARIAN_CAMP)

    def test_human_and_barbarian_phases_are_rejected(self):
        game,unit = test_settler_ai.SettlerAITests().fixture()
        for owner in (0,unit.owner):
            with self.assertRaisesRegex(ValueError,'nonhuman'):
                CivilizationAI().play_movement(game,owner,rng=Random(0))
