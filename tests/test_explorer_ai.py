from dataclasses import replace
from random import Random
import unittest

from civ3_ai.explorer_ai import ExplorationPlan, plan_exploration, advance_exploration_plan, exploration_score
from openciv3.pathfinding import UnitPath
from openciv3.unit_movement import MoveStatus
from openciv3.unit_lifecycle import remove_unit
from openciv3.visibility import TileKnowledge, unit_sight
from openciv3.unit_rules import UnitAbility, UnitDomain
import test_pathfinding


class ExplorerAITests(unittest.TestCase):
    def fixture(self):
        game, unit = test_pathfinding.PathfindingTests().fixture()
        game.players[unit.owner].human = False
        knowledge = TileKnowledge()
        knowledge.reveal(game.world, unit_sight(game.world, game.world.tile_at(unit.x,unit.y)))
        game.visibility[unit.owner] = knowledge
        return game, unit

    def test_reservations_spread_explorers_and_release_on_death(self):
        game, unit = self.fixture()
        first = plan_exploration(game,unit)
        other = replace(unit,id=game.allocate_unit_id())
        game.units.append(other)
        second = plan_exploration(game,other)
        self.assertNotEqual(first.path.destination,second.path.destination)
        self.assertIsNone(exploration_score(game,other,game.world.tile_at(*first.path.destination)))
        remove_unit(game,other)
        self.assertNotIn(other.id,game.visibility[unit.owner].exploration_targets)

    def test_movement_reveals_target_and_releases_reservation(self):
        game, unit = self.fixture()
        plan = plan_exploration(game,unit)
        target = plan.path.destination
        for _ in range(20):
            unit.movement_remaining = 2
            result = advance_exploration_plan(game,unit,plan,rng=Random(0))
            plan = result.plan
            if plan is None:
                break
        self.assertIsNone(plan)
        self.assertIn(target,game.visibility[unit.owner].known)
        self.assertNotIn(unit.id,game.visibility[unit.owner].exploration_targets)

    def test_revealed_targets_end_without_movement(self):
        game, unit = self.fixture()
        plan = plan_exploration(game,unit)
        game.visibility[unit.owner].known.add(plan.path.destination)
        result = advance_exploration_plan(game,unit,plan,rng=Random(0))
        self.assertIsNone(result.plan)
        self.assertIsNone(result.movement)

    def test_no_frontier_marks_only_oceans_explored(self):
        game, unit = self.fixture()
        knowledge = game.visibility[unit.owner]
        knowledge.frontier.clear()
        self.assertIsNone(plan_exploration(game,unit))
        self.assertFalse(knowledge.fully_explored_oceans)
        game.scenario.rules = replace(game.scenario.rules,units=(replace(game.scenario.rules.units[0],domain=UnitDomain.SEA),))
        self.assertIsNone(plan_exploration(game,unit))
        self.assertTrue(knowledge.fully_explored_oceans)

    def test_naval_explorer_crosses_risky_water_only_if_it_can_reach_safety(self):
        game, unit = self.fixture()
        rules = game.scenario.rules
        ship = replace(rules.units[0], domain=UnitDomain.SEA, movement=2, abilities=UnitAbility.SINK_IN_SEA)
        game.scenario.rules = replace(rules, units=(ship,))
        game.cities.clear()
        game.ownership.clear()
        for point, terrain in (((10, 10), 11), ((11, 9), 12), ((12, 8), 11)):
            test_pathfinding.PathfindingTests().change(game, point, base_terrain=terrain)
        plan = ExplorationPlan(UnitPath((12, 8), ((11, 9), (12, 8)), True), 10)
        unit.movement_remaining = 1
        self.assertIsNone(advance_exploration_plan(game, unit, plan, rng=Random(0)).movement)
        self.assertEqual((unit.x, unit.y), (10, 10))
        unit.movement_remaining = 2

        crossing = advance_exploration_plan(game, unit, plan, rng=Random(0))
        self.assertEqual(crossing.movement.status, MoveStatus.MOVED)
        self.assertIn((12, 8), game.visibility[unit.owner].known)
        self.assertIsNotNone(crossing.plan)
        arrival = advance_exploration_plan(game, unit, crossing.plan, rng=Random(0))
        self.assertEqual(arrival.movement.status, MoveStatus.MOVED)
        self.assertEqual((unit.x, unit.y), (12, 8))
        self.assertIsNone(arrival.plan)

    def test_cities_never_become_exploration_targets(self):
        game, unit = self.fixture()
        city = game.cities[0]
        self.assertIsNone(exploration_score(game,unit,game.world.tile_at(city.x,city.y)))
