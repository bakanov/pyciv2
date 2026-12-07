from dataclasses import replace
import unittest

from openciv3.combat import CombatOutcome as O
from openciv3.diplomacy import Relationship
from openciv3.unit_animation import facing
from openciv3.unit_entry import EntryIntent
from openciv3.unit_movement import AttackCue, move_unit, follow_path, MoveStatus as S
from openciv3.unit_rules import UnitAbility
from openciv3.pathfinding import UnitPath, find_goto_path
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
        replay = result.combat.replay
        self.assertIsNotNone(replay)
        self.assertEqual((replay.attacker.x, replay.attacker.y), (10, 10))
        self.assertEqual((replay.defender.id, replay.defender.hit_points), (defender.id, 1))
        self.assertEqual(replay.health_after_rounds[-1], (replay.attacker.hit_points, 0))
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

    def test_retreat_reverses_the_attacker_broadside_bearing(self):
        game, attacker, _ = test_combat.CombatTests().fixture(attacker_speed=2)
        rules = game.scenario.rules
        kind = rules.units[attacker.prototype]
        game.scenario.rules = replace(rules, units=(replace(kind, abilities=kind.abilities | UnitAbility.TURN_TO_ATTACK),
                                                    *rules.units[1:]))
        attacker.hit_points = 1
        result = move_unit(game, attacker, game.world.tile_at(12, 10), rng=test_combat.FixedRandom([0.99, 0]))

        self.assertEqual(result.combat.outcome, O.ATTACKER_RETREATED)
        self.assertEqual((attacker.x, attacker.y), (10, 10))
        self.assertEqual(facing(attacker, game.world), 'S')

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

    def enemy_city(self, game, defender, *, x=12):
        city = game.cities[0]
        enemy = replace(city, id=1, owner=defender.owner, name='Rival City', x=x, buildings=[], culture={defender.owner: 15},
                        residents=[replace(person, city=1, nationality=defender.owner, tile_worked=None) for person in city.residents])
        game.cities.append(enemy)
        refresh_ownership(game)
        return enemy

    def test_winning_the_city_transfers_ownership_and_preserves_population(self):
        game, attacker, defender = self.fixture()
        enemy = self.enemy_city(game, defender)
        result = move_unit(game,attacker,game.world.tile_at(12,10),rng=test_combat.FixedRandom([0,0.99]))
        self.assertEqual(result.status,S.MOVED)
        self.assertEqual((result.city_captured.city_id, result.city_captured.former_owner), (enemy.id, defender.owner))
        captured = next(city for city in game.cities if city.id == enemy.id)
        self.assertEqual((captured.owner, captured.name, captured.size), (attacker.owner, enemy.name, enemy.size))
        self.assertEqual(captured.culture, enemy.culture)
        self.assertEqual(game.ownership[(enemy.x, enemy.y)], enemy.id)
        self.assertEqual(game.world.tile_at(enemy.x, enemy.y).ruin, 0)
        self.assertTrue(game.players[defender.owner].defeated)
        self.assertIn(attacker,game.units)
        game.validate()

    def test_friendly_unit_on_the_tile_does_not_block_advancing_after_combat(self):
        game, attacker, defender = self.fixture()
        friendly = replace(attacker, id=2, x=defender.x, y=defender.y)
        game.units.append(friendly)
        result = move_unit(game, attacker, game.world.tile_at(12, 10), rng=test_combat.FixedRandom([0, 0.99]))
        self.assertEqual(result.status, S.MOVED)
        self.assertEqual((attacker.x, attacker.y), (friendly.x, friendly.y))

    def test_adjacent_enemy_city_order_can_request_war_across_closed_borders(self):
        game, attacker, defender = self.fixture()
        self.enemy_city(game, defender)
        game.diplomacy.relationships[attacker.owner, defender.owner] = Relationship()
        game.diplomacy.experimental = True
        tile = game.world.tile_at(12, 10)
        game.visibility[attacker.owner].observe(game.world, {(10, 10), (12, 10)})

        self.assertTrue(find_goto_path(game, attacker, tile).reachable)
        step = move_unit(game, attacker, tile, rng=test_combat.FixedRandom([]))
        self.assertEqual((step.status, step.intent), (S.INTERACTION, EntryIntent.WAR_DECLARATION))
        self.assertFalse(game.diplomacy.at_war(attacker.owner, defender.owner))
        self.assertEqual((attacker.x, attacker.y), (10, 10))

    def test_visible_city_is_a_route_endpoint_in_war_and_requires_an_attacking_unit(self):
        game, attacker, defender = self.fixture()
        defender.x = 16
        city = self.enemy_city(game, defender, x=14)
        game.visibility[attacker.owner].observe(game.world, {(10, 10), (12, 10), (14, 10)})
        target = game.world.tile_at(city.x, city.y)
        route = find_goto_path(game, attacker, target)
        self.assertTrue(route.reachable)
        self.assertEqual(route.steps[-1], (14, 10))

        rules = game.scenario.rules
        game.scenario.rules = replace(rules, units=(replace(rules.units[0], attack=0), *rules.units[1:]))
        self.assertFalse(find_goto_path(game, attacker, target).reachable)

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
