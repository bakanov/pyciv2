from dataclasses import replace
from random import Random
import unittest

from civ3_ai.civilization_ai import CivilizationAI
from civ3_ai.defender_ai import defense_scores, plan_city_defense, advance_defense_plan, defend_in_place
from openciv3.unit_lifecycle import remove_unit
from openciv3.unit_rules import UnitDomain
from openciv3.unit_movement import MoveStatus
import test_combat
import test_pathfinding


class DefenderAITests(unittest.TestCase):
    def fixture(self):
        game, unit, enemy = test_combat.CombatTests().fixture()
        game.units.remove(enemy)
        game.players[unit.owner].human = False
        unit.x,unit.y = 12,10
        game.cities.append(replace(game.cities[0],id=1,x=16,y=10))
        return game,unit

    def test_scores_distance_garrison_and_assignments(self):
        game,unit = self.fixture()
        self.assertEqual(defense_scores(game,unit,1),{0:9,1:8})
        first = plan_city_defense(game,unit)
        self.assertEqual(first.city,0)
        other = replace(unit,id=game.allocate_unit_id(),defender_destination=None)
        game.units.append(other)
        self.assertEqual(plan_city_defense(game,other).city,1)
        guard = replace(other,id=game.allocate_unit_id(),x=16,y=10,defender_destination=None)
        game.units.append(guard)
        self.assertEqual(defense_scores(game,unit,1),{0:6,1:-5})
        remove_unit(game,other)
        self.assertIsNone(other.defender_destination)
        self.assertEqual(defense_scores(game,unit,1)[1],-2)
        guard.transported_by = unit.id
        self.assertEqual(defense_scores(game,unit,1)[1],8)
        guard.transported_by = None
        guard.owner = 1
        self.assertEqual(defense_scores(game,unit,1)[1],8)

    def test_unreachable_first_choice_falls_back_to_reachable_city(self):
        game, unit = self.fixture()
        first, second = game.cities
        test_pathfinding.PathfindingTests().change(game, (first.x, first.y), continent=1)
        self.assertGreater(defense_scores(game, unit, 1)[first.id],
                           defense_scores(game, unit, 1)[second.id])
        plan = plan_city_defense(game, unit)
        self.assertEqual(plan.city, second.id)
        self.assertEqual(unit.defender_destination, (second.x, second.y))

    def test_detached_defender_plan_persists_city_reservation(self):
        game, unit = self.fixture()
        planner = CivilizationAI()
        game, plan = planner.choose_plan_state(game, replace(unit))

        self.assertEqual(plan.city, 0)
        self.assertEqual(game.units[0].defender_destination, (10, 10))
        following = replace(unit, id=game.allocate_unit_id(), defender_destination=None)
        game.units.append(following)
        _, second = planner.choose_plan_state(game, replace(following))

        self.assertEqual(second.city, 1)

        game, cleared = planner._clear(game, replace(game.units[0]))
        self.assertIsNone(cleared.defender_destination)
        self.assertIsNone(game.units[0].defender_destination)

    def test_no_city_or_nonpositive_score_and_forced_assignment(self):
        game,unit = self.fixture()
        for city in game.cities:
            game.units.append(replace(unit,id=game.allocate_unit_id(),x=city.x,y=city.y))
        self.assertIsNone(plan_city_defense(game,unit,1))
        self.assertIsNotNone(plan_city_defense(game,unit,2**31-1))
        game.cities.clear()
        self.assertIsNone(plan_city_defense(game,unit,2**31-1))

    def test_nonland_units_defend_in_place(self):
        game,unit = self.fixture()
        game.scenario.rules = replace(game.scenario.rules,units=(replace(game.scenario.rules.units[0],domain=UnitDomain.SEA),))
        plan = plan_city_defense(game,unit)
        self.assertEqual(plan.path.destination,(unit.x,unit.y))
        self.assertIsNone(advance_defense_plan(game,unit,plan,rng=Random(0)).plan)
        self.assertTrue(unit.fortified)

    def test_move_then_fortify_on_next_action(self):
        game,unit = self.fixture()
        plan = plan_city_defense(game,unit)
        result = advance_defense_plan(game,unit,plan,rng=Random(0))
        self.assertEqual(result.movement.status,MoveStatus.MOVED)
        self.assertEqual((unit.x,unit.y),(10,10))
        self.assertFalse(unit.fortified)
        result = advance_defense_plan(game,unit,result.plan,rng=Random(0))
        self.assertIsNone(result.plan)
        self.assertTrue(unit.fortified)
        self.assertEqual(unit.defender_destination,(10,10))

    def test_defender_routes_around_a_neutral_unit_and_keeps_its_city_assignment(self):
        game, unit = self.fixture()
        city = game.cities.pop(0)
        game.ownership = {point: owner for point, owner in game.ownership.items() if owner != city.id}
        plan = plan_city_defense(game, unit)
        assert plan is not None and len(plan.path.steps) > 1
        blocked = plan.path.steps[0]
        neutral = replace(unit, id=game.allocate_unit_id(), owner=1, x=blocked[0], y=blocked[1],
                          defender_destination=None)
        game.units.append(neutral)
        game.diplomacy.relationships[unit.owner, neutral.owner].at_war = False

        result = advance_defense_plan(game, unit, plan, rng=Random(0))

        self.assertEqual(result.movement.status, MoveStatus.MOVED)
        self.assertNotEqual((unit.x, unit.y), blocked)
        self.assertEqual(result.plan.path.destination, plan.path.destination)
        self.assertEqual(result.plan.city, plan.city)
        self.assertFalse(game.diplomacy.at_war(unit.owner, neutral.owner))

    def test_exhaustion_retains_plan_and_lost_city_cancels(self):
        game,unit = self.fixture()
        plan = plan_city_defense(game,unit)
        unit.movement_remaining = 0
        result = advance_defense_plan(game,unit,plan,rng=Random(0))
        self.assertEqual(result.plan,plan)
        self.assertEqual(result.movement.status,MoveStatus.EXHAUSTED)
        game.cities[0].owner = 1
        result = advance_defense_plan(game,unit,plan,rng=Random(0))
        self.assertIsNone(result.plan)
        self.assertIsNone(unit.defender_destination)

    def test_unreachable_city_retires_assignment(self):
        game,unit = self.fixture()
        terrain = replace(game.scenario.rules.terrains[0],impassable=True)
        game.scenario.rules = replace(game.scenario.rules,terrains=game.scenario.rules.terrains+(terrain,))
        for city in game.cities:
            test_pathfinding.PathfindingTests().change(
                game, (city.x, city.y), overlay_terrain=len(game.scenario.rules.terrains)-1)
        unit.defender_destination = (10, 10)
        self.assertIsNone(plan_city_defense(game, unit))
        self.assertIsNone(unit.defender_destination)
