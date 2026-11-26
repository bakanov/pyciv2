from dataclasses import replace
import unittest

from openciv3.combat import CombatOutcome as O
from openciv3.unit_animation import facing
from openciv3.unit_movement import AttackCue, move_unit, follow_path, MoveStatus as S
from openciv3.pathfinding import UnitPath
from openciv3.city_culture import refresh_ownership
import test_combat


class CombatMovementTests(unittest.TestCase):
    def fixture(self):
        game,attacker,defender = test_combat.CombatTests().fixture()
        defender.hit_points = 1
        return game,attacker,defender

    def test_victory_advances_after_last_movement_point(self):
        game,attacker,defender = self.fixture()
        attacker.movement_remaining = 0.5
        result = move_unit(game,attacker,game.world.tile_at(12,10),rng=test_combat.FixedRandom([0,0.99]))
        self.assertEqual(result.status,S.MOVED)
        self.assertEqual(result.combat.outcome,O.DEFENDER_KILLED)
        self.assertEqual(result.attack_cue, AttackCue(attacker.id, (10, 10), (12, 10), defender.id))
        self.assertEqual(result.cost,2)
        self.assertEqual(facing(attacker, game.world), 'E')
        self.assertEqual((attacker.x,attacker.y,attacker.movement_remaining),(12,10,0))
        game.validate()

    def test_another_defender_stops_advance_and_charges_one(self):
        game,attacker,defender = self.fixture()
        game.cities.append(replace(game.cities[0],id=1,owner=1,x=16,residents=list(game.cities[0].residents)))
        other = replace(defender,id=2)
        game.units.append(other)
        result = move_unit(game,attacker,game.world.tile_at(12,10),rng=test_combat.FixedRandom([0,0.99]))
        self.assertEqual(result.status,S.COMBAT)
        self.assertEqual((attacker.x,attacker.y),(10,10))
        self.assertEqual(attacker.movement_remaining,1)
        self.assertIn(other,game.units)
        self.assertEqual(facing(attacker, game.world), 'W')

    def test_death_does_not_advance(self):
        game,attacker,defender = self.fixture()
        attacker.hit_points = 1
        result = move_unit(game,attacker,game.world.tile_at(12,10),rng=test_combat.FixedRandom([0.99,0.99,0.99]))
        self.assertEqual(result.status,S.KILLED)
        self.assertEqual(result.combat.outcome,O.ATTACKER_KILLED)
        self.assertEqual(result.attack_cue, AttackCue(attacker.id, (10, 10), (12, 10), defender.id))
        self.assertNotIn(attacker,game.units)
        game.validate()

    def test_path_cancels_after_combat(self):
        game,attacker,defender = self.fixture()
        path = UnitPath((14,10),((12,10),(14,10)),True)
        progress = follow_path(game,attacker,path,rng=test_combat.FixedRandom([0,0.99]))
        self.assertTrue(progress.cancelled)
        self.assertEqual(len(progress.moves),1)
        self.assertEqual(progress.remaining.steps,())
        self.assertEqual((attacker.x,attacker.y),(12,10))

    def test_city_victory_destroys_city_and_preserves_attacker(self):
        game,attacker,defender = self.fixture()
        city = game.cities[0]
        enemy = replace(city,id=1,owner=1,x=12,residents=[replace(r,city=1,tile_worked=None) for r in city.residents],buildings=[])
        game.cities.append(enemy)
        refresh_ownership(game)
        result = move_unit(game,attacker,game.world.tile_at(12,10),rng=test_combat.FixedRandom([0,0.99]))
        self.assertEqual(result.status,S.MOVED)
        self.assertEqual(result.city_destroyed.city_id,1)
        self.assertNotIn(enemy,game.cities)
        self.assertIn(attacker,game.units)
        game.validate()

    def test_undefended_city_is_raided_by_barbarian(self):
        game,attacker,defender = self.fixture()
        game.units.remove(defender)
        attacker.owner = 0
        attacker.x,attacker.y = 12,10
        city = game.cities[0]
        gold = game.players[city.owner].gold
        result = move_unit(game,attacker,game.world.tile_at(10,10),rng=test_combat.FixedRandom([]))
        self.assertEqual(result.status,S.KILLED)
        self.assertEqual(result.raid.gold_taken,gold//4)
        self.assertEqual((result.raid.city_owner, result.raid.city_name), (city.owner, city.name))
        self.assertIn(city,game.cities)
        self.assertNotIn(attacker,game.units)
        game.validate()
