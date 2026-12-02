from dataclasses import replace
from random import Random
import unittest

from civ3_ai.barbarian_ai import BarbarianAction as A, play_barbarian_unit, play_barbarian_turn, should_wake
from civ3_ai.combat_ai import plan_combat
from openciv3.unit_rules import UnitAbility
from openciv3.visibility import TileKnowledge, unit_sight
from openciv3.world import Overlay
import test_combat
import test_pathfinding
import test_barbarian_spawning


class BarbarianAITests(unittest.TestCase):
    def fixture(self):
        game, unit, enemy = test_combat.CombatTests().fixture()
        unit.owner = 0
        game.cities.clear()
        game.ownership.clear()
        knowledge = TileKnowledge()
        knowledge.reveal(game.world,unit_sight(game.world,game.world.tile_at(unit.x,unit.y)))
        game.visibility[0] = knowledge
        return game,unit,enemy

    def test_lone_camp_guard_defends_even_when_raging(self):
        game,unit,enemy = self.fixture()
        game.barbarian_activity = 3
        test_pathfinding.PathfindingTests().change(game,(unit.x,unit.y),overlays=Overlay.BARBARIAN_CAMP)
        result = play_barbarian_unit(game,unit,rng=Random(0))
        self.assertEqual(result.action,A.DEFEND)
        self.assertTrue(unit.fortified)
        self.assertEqual((unit.x,unit.y),(10,10))

    def test_sleep_wake_and_disabled_activity(self):
        game,unit,enemy = self.fixture()
        unit.fortified = True
        self.assertTrue(should_wake(game,unit))
        game.barbarian_activity = -1
        self.assertEqual(play_barbarian_unit(game,unit,rng=Random(0)).action,A.SLEEP)
        game.units.remove(enemy)
        game.barbarian_activity = 1
        self.assertFalse(should_wake(game,unit))
        self.assertEqual(play_barbarian_unit(game,unit,rng=Random(0)).action,A.SLEEP)

    def test_raging_attacks_and_uses_shared_combat(self):
        game,unit,enemy = self.fixture()
        unit.fortified = True
        game.barbarian_activity = 3
        result = play_barbarian_unit(game,unit,rng=test_combat.FixedRandom([0,0,0.5,0,0]))
        self.assertEqual(result.action,A.ATTACK)
        self.assertIsNotNone(result.moves[-1].combat)
        self.assertNotIn(enemy,game.units)

    def test_rerouted_barbarian_ends_on_the_combat_tile(self):
        game, unit, enemy = test_combat.CombatTests().fixture(attacker_speed=4)
        unit.owner = 0
        unit.movement_remaining = 4
        enemy.x, enemy.y = 12, 12
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, units=(rules.units[0], replace(rules.units[1], attack=50)))
        city = replace(game.cities[0], owner=enemy.owner, x=10, y=16)
        game.cities = [city]
        game.ownership = {(city.x, city.y): city.id}
        game.visibility[0].known = {(10, 10), (10, 16)}
        game.barbarian_activity = 3
        self.assertEqual(plan_combat(game, unit).path.steps, ((10, 12), (10, 14), (10, 16)))

        result = play_barbarian_unit(game, unit, rng=test_combat.FixedRandom([0, 0, 0.5, 0, 0]))
        self.assertEqual(result.action, A.ATTACK)
        self.assertEqual(result.moves[-1].attack_cue.target, (12, 12))
        self.assertEqual((unit.previous_x, unit.previous_y), (10, 12))
        self.assertEqual((unit.x, unit.y, unit.movement_remaining), (12, 12, 1))

    def test_radar_from_the_same_stack_can_wake_a_guard(self):
        game, guard, enemy = self.fixture()
        enemy.x, enemy.y = 14, 10
        rules = game.scenario.rules
        scout = replace(rules.units[0], abilities=rules.units[0].abilities | UnitAbility.RADAR)
        game.scenario.rules = replace(rules, units=(*rules.units, scout))
        guard.fortified = True
        self.assertFalse(should_wake(game, guard))
        game.units.append(replace(guard, id=2, prototype=len(rules.units)))
        self.assertTrue(should_wake(game, guard))

    def test_sedentary_defends_and_roaming_can_explore(self):
        game,unit,enemy = self.fixture()
        game.barbarian_activity = 0
        self.assertEqual(play_barbarian_unit(game,unit,rng=Random(0)).action,A.DEFEND)
        unit.fortified = False
        game.units.remove(enemy)
        game.barbarian_activity = 1
        result = play_barbarian_unit(game,unit,rng=test_barbarian_spawning.Draws([0]))
        self.assertEqual(result.action,A.EXPLORE)
        self.assertTrue(result.moves)

    def test_turn_marks_phase_complete_and_rejects_repeat(self):
        game,unit,enemy = self.fixture()
        game.barbarian_activity = 0
        game.players[0].has_played_current_turn = False
        self.assertEqual(len(play_barbarian_turn(game,rng=Random(0))),1)
        self.assertTrue(game.players[0].has_played_current_turn)
        with self.assertRaisesRegex(ValueError,'already ended'):
            play_barbarian_turn(game,rng=Random(0))
