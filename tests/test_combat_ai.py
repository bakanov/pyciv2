from dataclasses import replace
from random import Random
import unittest

from civ3_ai.combat_ai import CombatPlan, advance_combat_plan, plan_camp_attack, plan_combat, score_target
from openciv3.pathfinding import find_path
from openciv3.unit_movement import MoveStatus
from openciv3.unit_rules import UnitDomain
from openciv3.world import Overlay
import test_combat
import test_pathfinding


class CombatAITests(unittest.TestCase):
    def fixture(self):
        game, attacker, defender = test_combat.CombatTests().fixture()
        game.players[attacker.owner].human = False
        return game, attacker, defender

    def test_threat_score_and_unguarded_city_priority(self):
        game, unit, enemy = self.fixture()
        game.ownership.clear()
        tile = game.world.tile_at(enemy.x, enemy.y)
        # Enemy adjacent to our city and attacker: 3*attack + attack - distance².
        self.assertEqual(score_target(game, unit, tile), 15)
        game.ownership[(enemy.x, enemy.y)] = game.cities[0].id
        self.assertEqual(score_target(game, unit, tile), 27)
        city = replace(game.cities[0], id=1, owner=enemy.owner, x=10, y=12)
        game.cities.append(city)
        plan = plan_combat(game, unit)
        self.assertEqual(plan.path.destination, (12,10))
        game.ownership.clear()
        plan = plan_combat(game, unit)
        self.assertEqual(plan.path.destination, (10,12))
        self.assertEqual(plan.score, 19)

    def test_unknown_and_wrong_domain_targets_are_ignored(self):
        game, unit, enemy = self.fixture()
        game.visibility[unit.owner].known.remove((enemy.x, enemy.y))
        self.assertIsNone(plan_combat(game, unit))
        game.visibility[unit.owner].known.add((enemy.x, enemy.y))
        test_pathfinding.PathfindingTests().change(game,(enemy.x,enemy.y),base_terrain=11,overlay_terrain=11)
        self.assertIsNone(plan_combat(game, unit))

    def test_barbarian_targets_are_local_even_with_shared_knowledge(self):
        game, unit, enemy = self.fixture()
        unit.owner = 0
        game.cities.clear()
        game.ownership.clear()
        game.visibility[0].known = {(t.x,t.y) for t in game.world.tiles}
        enemy.x, enemy.y = 18,14
        self.assertIsNone(plan_combat(game, unit))
        enemy.x, enemy.y = 16,10
        self.assertEqual(plan_combat(game, unit).path.destination, (16,10))

    def test_unreachable_best_target_falls_back(self):
        game, unit, enemy = self.fixture()
        # Strongest nearby threat is impassable to this unit.
        impassable = replace(game.scenario.rules.terrains[0], impassable=True)
        game.scenario.rules = replace(game.scenario.rules, terrains=game.scenario.rules.terrains+(impassable,))
        test_pathfinding.PathfindingTests().change(game,(enemy.x,enemy.y),overlay_terrain=len(game.scenario.rules.terrains)-1)
        game.units.append(replace(enemy,id=2,x=10,y=14))
        self.assertEqual(plan_combat(game, unit).path.destination, (10,14))

    def test_camp_planning_uses_sight_memory_and_reachable_routes(self):
        game, unit, enemy = self.fixture()
        game.units.remove(enemy)
        helper = test_pathfinding.PathfindingTests()
        near, far = (12, 10), (10, 14)
        helper.change(game, near, overlays=Overlay.BARBARIAN_CAMP, continent=7)
        helper.change(game, far, overlays=Overlay.BARBARIAN_CAMP)
        knowledge = game.visibility[unit.owner]
        knowledge.visible.add(near)
        knowledge.visible.discard(far)
        knowledge.known.add(far)
        knowledge.known_overlays.pop(far, None)
        self.assertIsNone(plan_camp_attack(game, unit))
        knowledge.known_overlays[far] = Overlay.BARBARIAN_CAMP
        self.assertEqual(plan_camp_attack(game, unit).path.destination, far)
        helper.change(game, far, overlays=Overlay(0))
        self.assertEqual(plan_camp_attack(game, unit).path.destination, far)
        knowledge.visible.add(far)
        self.assertIsNone(plan_camp_attack(game, unit))

    def test_camp_target_does_not_require_declaring_war_on_its_occupants(self):
        game, unit, other = self.fixture()
        point = other.x, other.y
        test_pathfinding.PathfindingTests().change(game, point, overlays=Overlay.BARBARIAN_CAMP)
        game.visibility[unit.owner].visible.add(point)
        relation = game.diplomacy.relationships[unit.owner, other.owner]
        self.assertEqual(plan_camp_attack(game, unit).path.destination, point)
        relation.at_war = False
        self.assertIsNone(plan_camp_attack(game, unit))

    def test_stale_target_and_exhausted_route(self):
        game, unit, enemy = self.fixture()
        plan = plan_combat(game, unit)
        unit.movement_remaining = 0
        step = advance_combat_plan(game, unit, plan, rng=Random(0))
        self.assertEqual(step.movement.status, MoveStatus.EXHAUSTED)
        self.assertEqual(step.plan, plan)
        game.units.remove(enemy)
        self.assertIsNone(advance_combat_plan(game, unit, plan, rng=Random(0)).movement)

    def test_combat_executes_and_retires_old_plan(self):
        game, unit, enemy = self.fixture()
        result = advance_combat_plan(game, unit, plan_combat(game, unit),
            rng=test_combat.FixedRandom([0,0,0.5,0,0]))
        self.assertIsNotNone(result.movement.combat)
        self.assertIsNone(result.plan)
        self.assertNotIn(enemy, game.units)
        self.assertEqual((unit.x,unit.y),(12,10))

    def test_adjacent_threat_causes_replanning(self):
        game, unit, enemy = self.fixture()
        distant = replace(enemy,id=2,x=16,y=10)
        game.units.append(distant)
        path = find_path(game, unit, game.world.tile_at(16,10))
        result = advance_combat_plan(game, unit, CombatPlan(path, -9),
            rng=test_combat.FixedRandom([0,0,0.5,0,0]))
        self.assertIsNotNone(result.movement.combat)
        self.assertNotIn(enemy, game.units)
        self.assertEqual((unit.x, unit.y), (12,10))
