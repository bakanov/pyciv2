from dataclasses import replace
from random import Random
import unittest

from civ3_ai.civilization_ai import CivilizationAI, MissionTask
from civ3_ai.defender_ai import DefensePlan
from civ3_ai.combat_ai import CombatPlan
from civ3_ai.worker_ai import WorkerPlan
from openciv3.cities import City, Resident
from openciv3.diplomacy import Relationship
from openciv3.pathfinding import UnitPath
from openciv3.unit_missions import SettlerMission
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitOrder, UnitStrategy
from openciv3.unit_turns import begin_unit_turn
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

    def test_fortified_warship_engages_visible_enemies_when_safe(self):
        for case in ('combat', 'peace', 'fog', 'cargo', 'transport', 'ocean'):
            with self.subTest(case=case):
                game, ship, enemy = test_combat_ai.CombatAITests().fixture()
                rules = game.scenario.rules
                strategy = UnitStrategy.NAVAL_TRANSPORT if case == 'transport' else UnitStrategy.NAVAL_POWER
                cruiser = replace(rules.units[0], domain=UnitDomain.SEA, capacity=2, strategies=strategy,
                                  abilities=UnitAbility.SINK_IN_OCEAN, orders=UnitOrder.UNLOAD)
                target_kind = replace(rules.units[1], domain=UnitDomain.SEA)
                game.scenario.rules = replace(rules, units=(cruiser, target_kind, rules.units[0]))
                point = enemy.x, enemy.y
                terrain = 13 if case == 'ocean' else 11
                test_pathfinding.PathfindingTests().change(game, point, base_terrain=terrain, overlay_terrain=terrain)
                ship.movement_remaining = 2
                ship.fortified = True
                enemy.hit_points = 1
                game.diplomacy.relationships[ship.owner, enemy.owner].at_war = case != 'peace'
                if case == 'fog':
                    game.visibility[ship.owner].visible.discard(point)
                if case == 'cargo':
                    game.units.append(replace(ship, id=game.allocate_unit_id(), prototype=2, transported_by=ship.id))

                reports = CivilizationAI().play_movement(game, ship.owner, rng=test_combat.FixedRandom([0, 0.99]))
                if case == 'combat':
                    engagement = next(move.combat for report in reports for move in report.moves)
                    self.assertIsNotNone(engagement)
                    self.assertNotIn(enemy, game.units)
                    self.assertEqual((ship.x, ship.y), point)
                else:
                    self.assertFalse(any(report.moves for report in reports))
                    self.assertIn(enemy, game.units)
                    self.assertTrue(ship.fortified)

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

    def test_bomber_uses_legal_airfields_and_carriers(self):
        for case in ('airfield', 'carrier', 'full carrier', 'spent target'):
            with self.subTest(case=case):
                game, aircraft, defender = test_combat_ai.CombatAITests().fixture()
                rules = game.scenario.rules
                bomber = replace(rules.units[0], domain=UnitDomain.AIR, operational_range=1,
                                 orders=UnitOrder.BOMBING | UnitOrder.REBASE, bombard_strength=10, rate_of_fire=1)
                carrier_kind = replace(rules.units[0], domain=UnitDomain.SEA, capacity=1,
                                       strategies=UnitStrategy.NAVAL_CARRIER, abilities=UnitAbility.CAN_CARRY_AIRCRAFT,
                                       orders=UnitOrder.UNLOAD)
                parked_aircraft = replace(bomber, orders=UnitOrder(0))
                game.scenario.rules = replace(rules, units=(bomber, rules.units[1], carrier_kind, parked_aircraft))
                defender.x, defender.y = 16, 10
                if case == 'spent target':
                    defender.hit_points = 1
                helper = test_pathfinding.PathfindingTests()
                destination = (14, 10)
                carrier_id = None
                if case == 'airfield':
                    helper.change(game, destination, overlays=Overlay.AIRFIELD, installation_owner=aircraft.owner)
                else:
                    helper.change(game, destination, base_terrain=11, overlay_terrain=11)
                    carrier_id = game.allocate_unit_id()
                    carrier = replace(aircraft, id=carrier_id, prototype=2, x=14, y=10, fortified=True)
                    game.units.append(carrier)
                    if case == 'full carrier':
                        game.units.append(replace(carrier, id=game.allocate_unit_id(), prototype=3,
                                                  transported_by=carrier_id))
                game.visibility[aircraft.owner].visible.update((destination, (defender.x, defender.y)))
                ai = CivilizationAI()
                reports = ai.play_movement(game, aircraft.owner, rng=test_combat.FixedRandom([]))
                report = next(item for item in reports if item.unit == aircraft.id)
                if case in ('airfield', 'carrier'):
                    self.assertIsNotNone(report.rebase)
                    self.assertEqual((aircraft.x, aircraft.y, aircraft.movement_remaining), (*destination, 0))
                    self.assertEqual(aircraft.transported_by, carrier_id)
                    game.players[aircraft.owner].has_played_current_turn = False
                    begin_unit_turn(game, aircraft)
                    reports = ai.play_movement(game, aircraft.owner, rng=test_combat.FixedRandom([0]))
                    report = next(item for item in reports if item.unit == aircraft.id)
                    self.assertEqual(report.bombing.hits, 1)
                else:
                    self.assertIsNone(report.rebase)
                    self.assertEqual((aircraft.x, aircraft.y), (10, 10))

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

    def test_idle_workers_take_new_jobs_in_later_turns(self):
        for saved_fortification in (False, True):
            with self.subTest(saved_fortification=saved_fortification):
                game, unit = test_worker_ai.WorkerAITests().fixture()
                player = game.players[unit.owner]
                player.human = False
                rules = game.scenario.rules
                kind = replace(rules.units[unit.prototype], strategies=UnitStrategy.TERRAFORM,
                               orders=UnitOrder.BUILD_ROAD)
                game.scenario.rules = replace(rules, units=(kind,))
                city = game.cities[0]
                point = unit.x, unit.y
                for resident in city.residents:
                    resident.tile_worked = None
                game.ownership.clear()
                unit.fortified = saved_fortification
                ai = CivilizationAI()
                rng = Random(0)

                ai.play_movement(game, unit.owner, rng=rng)

                self.assertEqual(unit.fortified, saved_fortification)
                self.assertIsNone(unit.worker_job)
                self.assertNotIn(unit.id, ai.plans)
                city.residents[0].tile_worked = point
                game.ownership[point] = city.id
                player.has_played_current_turn = False
                begin_unit_turn(game, unit)

                ai.play_movement(game, unit.owner, rng=rng)

                self.assertFalse(unit.fortified)
                self.assertEqual(unit.worker_job, 0)
                self.assertGreater(unit.worker_progress, 0)

    def test_worker_finishes_active_job_before_resuming_ai_plan(self):
        for road_exists in (False, True):
            with self.subTest(road_exists=road_exists):
                game, unit = test_worker_ai.WorkerAITests().fixture()
                game.players[unit.owner].human = False
                game.players[unit.owner].has_played_current_turn = False
                rules = game.scenario.rules
                kind = replace(rules.units[unit.prototype], orders=UnitOrder.BUILD_ROAD | UnitOrder.BUILD_MINE)
                game.scenario.rules = replace(rules, units=(kind,))
                point = unit.x, unit.y
                if road_exists:
                    test_pathfinding.PathfindingTests().change(game, point, overlays=Overlay.ROAD)
                unit.worker_job = 0
                unit.worker_progress = 1.0
                unit.movement_remaining = 1.0
                mine_plan = WorkerPlan(UnitPath(point, (), True), 1)
                ai = CivilizationAI({unit.id: mine_plan})

                ai.play_movement(game, unit.owner, rng=Random(0))

                expected = (1, 2.0) if road_exists else (0, 3.0)
                self.assertEqual((unit.worker_job, unit.worker_progress), expected)
                self.assertEqual(ai.plans[unit.id], mine_plan)
                if road_exists:
                    continue
                for _ in range(2):
                    game.players[unit.owner].has_played_current_turn = False
                    begin_unit_turn(game, unit)
                    ai.play_movement(game, unit.owner, rng=Random(0))
                self.assertIsNone(unit.worker_job)
                self.assertTrue(game.world.tile_at(*point).overlays & Overlay.ROAD)
                game.players[unit.owner].has_played_current_turn = False
                begin_unit_turn(game, unit)
                ai.play_movement(game, unit.owner, rng=Random(0))
                self.assertEqual(unit.worker_job, 1)

    def test_only_city_defender_stays_put(self):
        game,unit,enemy = test_combat_ai.CombatAITests().fixture()
        game.scenario.rules = replace(game.scenario.rules,units=tuple(replace(kind,orders=UnitOrder(0)) for kind in game.scenario.rules.units))
        ai = CivilizationAI()
        self.assertIsInstance(ai.choose_plan(game,unit),DefensePlan)
        ai.play_movement(game,unit.owner,rng=Random(0))
        self.assertTrue(unit.fortified)
        self.assertEqual((unit.x,unit.y),(10,10))

    def test_settlement_movement_leaves_a_city_garrison(self):
        for guard_count in (1, 2):
            with self.subTest(guard_count=guard_count):
                game, settler = test_settler_ai.SettlerAITests().fixture()
                owner = settler.owner
                game.players[owner].human = False
                settler.movement_remaining = 1.0
                settler.settler_mission = SettlerMission('build_city', (16, 10))
                origin = settler.x, settler.y
                city_id = game.allocate_city_id()
                game.cities.append(City(city_id, owner, 'Alpha', *origin, True, False, 1, 1, False, None,
                                       residents=[Resident(0, owner, city_id)]))
                game.ownership[origin] = city_id
                rules = game.scenario.rules
                guard = replace(rules.units[0], defense=2, orders=UnitOrder(0))
                game.scenario.rules = replace(rules, units=(replace(rules.units[0], defense=0), guard))
                guards = [replace(settler, id=game.allocate_unit_id(), prototype=1, settler_mission=None)
                          for _ in range(guard_count)]
                game.units.extend(guards)

                CivilizationAI().play_movement(game, owner, rng=Random(0))

                self.assertEqual(sum((unit.x, unit.y) == origin and unit.fortified for unit in guards), 1)
                self.assertEqual((settler.x, settler.y) != origin, guard_count > 1)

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
