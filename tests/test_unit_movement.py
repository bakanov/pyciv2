from dataclasses import replace
from pathlib import Path
from random import Random
import unittest

from openciv3.deal_lifecycle import register_deal
from openciv3.diplomacy import INITIAL_PEACE, Relationship
from openciv3.diplomacy_actions import declare_war
from openciv3.json_rules import decode_global_rules, object_field
from openciv3.pathfinding import UnitPath, find_path
from openciv3.recurring_deals import DealDirection, DealKind, DealType, RecurringDeal
from openciv3.standalone import load_ruleset
from openciv3.unit_entry import EntryIntent
from openciv3.unit_movement import MoveStatus, move_unit, follow_path
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitOrder
from openciv3.world import Overlay
import test_pathfinding


class UnitMovementTests(unittest.TestCase):
    def fixture(self):
        return test_pathfinding.PathfindingTests().fixture()

    def change(self, game, point, **fields):
        return test_pathfinding.PathfindingTests().change(game, point, **fields)

    def test_move_consumes_points_and_updates_position_and_sight(self):
        game, unit = self.fixture()
        target = game.world.tile_at(12,10)
        game.visibility[unit.owner].known.clear()
        game.visibility[unit.owner].visible.clear()
        unit.movement_remaining = 0.25
        result = move_unit(game, unit, target)
        self.assertEqual(result.status, MoveStatus.MOVED)
        self.assertEqual((unit.previous_x, unit.previous_y, unit.x, unit.y), (10,10,12,10))
        self.assertEqual(unit.movement_remaining, 0)
        self.assertIn((14,10), game.visibility[unit.owner].known)
        self.assertIn((12,10), game.visibility[unit.owner].visible)

    def test_foreign_railroad_skips_the_run_with_right_of_passage(self):
        for right_of_passage in (False, True):
            with self.subTest(right_of_passage=right_of_passage):
                game, unit = self.fixture()
                self.change(game, (10, 10), overlays=Overlay.RAILROAD)
                target = self.change(game, (12, 10), overlays=Overlay.RAILROAD)
                rival = next(player.civilization for player in game.players
                             if player.included and player.civilization not in (0, unit.owner))
                game.cities.append(replace(game.cities[0], id=1, owner=rival, x=16))
                game.ownership[(12, 10)] = 1
                game.diplomacy.relationships[unit.owner, rival] = Relationship(right_of_passage=right_of_passage)
                game.diplomacy.relationships[rival, unit.owner] = Relationship(right_of_passage=right_of_passage)
                result = move_unit(game, unit, target)
                self.assertEqual(result.status, MoveStatus.MOVED)
                self.assertEqual(result.cost, 0 if right_of_passage else 1)
                self.assertEqual(result.move_replay is None, right_of_passage)

    def test_experimental_borders_block_routes_and_steps_without_a_current_grant(self):
        for human in (False, True):
            with self.subTest(human=human):
                game, unit = self.fixture()
                rival = next(player.civilization for player in game.players
                             if player.included and player.civilization not in (0, unit.owner))
                game.players[unit.owner].human = human
                game.diplomacy.experimental = True
                game.cities.append(replace(game.cities[0], id=1, owner=rival, x=16))
                game.ownership[12, 10] = 1
                target = game.world.tile_at(12, 10)
                self.assertFalse(find_path(game, unit, target).reachable)
                blocked = move_unit(game, unit, target)
                self.assertEqual((blocked.status, blocked.intent), (MoveStatus.BLOCKED, EntryIntent.NOTICE_PASSAGE))
                self.assertEqual((unit.x, unit.y), (10, 10))

                access = RecurringDeal(DealType.DIPLOMATIC_AGREEMENT, DealKind.ACCESS_GRANT,
                                       DealDirection.INBOUND, duration=2, start=game.turn)
                register_deal(game, rival, unit.owner, access)
                self.assertFalse(find_path(game, unit, target).reachable)
                register_deal(game, unit.owner, rival, access)
                planned = find_path(game, unit, target)
                self.assertEqual(planned.steps, ((12, 10),))
                self.assertTrue(planned.reachable)

                game.turn += 2
                self.assertEqual(follow_path(game, unit, planned).stopped.intent, EntryIntent.NOTICE_PASSAGE)
                self.assertFalse(find_path(game, unit, target).reachable)
                declare_war(game, unit.owner, rival, rng=Random(1))
                self.assertEqual(move_unit(game, unit, target).status, MoveStatus.MOVED)

    def test_blocked_and_exhausted_steps_do_not_mutate(self):
        game, unit = self.fixture()
        before = replace(unit)
        self.assertEqual(move_unit(game, unit, game.world.tile_at(16,10)).status, MoveStatus.BLOCKED)
        water = self.change(game, (12,10), base_terrain=11)
        game.visibility[unit.owner].known.clear()
        self.assertEqual(move_unit(game, unit, water).status, MoveStatus.BLOCKED)
        self.assertEqual(unit, before)
        unit.movement_remaining = 0
        self.assertEqual(move_unit(game, unit, game.world.tile_at(11,9)).status, MoveStatus.EXHAUSTED)
        self.assertEqual((unit.x,unit.y), (10,10))

    def test_hidden_enemy_requires_combat_and_does_not_move(self):
        game, unit = self.fixture()
        game.units.append(replace(unit, id=1, owner=1, x=12))
        game.diplomacy.relationships[unit.owner,1] = Relationship(at_war=True)
        game.diplomacy.relationships.pop((1, unit.owner), None)
        game.visibility[unit.owner].known.clear()
        game.visibility[unit.owner].visible.clear()
        before = replace(unit)
        result = move_unit(game, unit, game.world.tile_at(12,10))
        self.assertEqual((result.status, result.intent), (MoveStatus.INTERACTION, EntryIntent.FIGHT))
        self.assertEqual(unit,before)

    def test_board_transport_moves_cargo_then_disembarks(self):
        game, unit = self.fixture()
        transport_kind = replace(game.scenario.rules.units[0], domain=UnitDomain.SEA,
                                 orders=UnitOrder.UNLOAD, capacity=2)
        game.scenario.rules = replace(game.scenario.rules, units=(*game.scenario.rules.units,transport_kind))
        ship = replace(unit, id=1, prototype=1, x=11, y=9)
        game.units.append(ship)
        water = self.change(game, (11,9), base_terrain=11)
        next_water = self.change(game, (12,8), base_terrain=11)
        self.assertEqual(find_path(game, unit, water).steps, ((11, 9),))
        self.assertEqual(move_unit(game, unit, water).status, MoveStatus.MOVED)
        self.assertEqual(unit.transported_by, ship.id)
        self.assertTrue(unit.fortified)
        cargo_moves = unit.movement_remaining
        second_ship = replace(ship, id=2, x=12, y=8)
        game.units.append(second_ship)
        unit.movement_remaining = 1
        self.assertEqual(move_unit(game, unit, next_water).status, MoveStatus.BLOCKED)
        self.assertEqual(unit.transported_by, ship.id)
        unit.movement_remaining = cargo_moves
        self.assertEqual(move_unit(game, ship, next_water).status, MoveStatus.MOVED)
        self.assertEqual((unit.x,unit.y), (12,8))
        self.assertEqual(unit.movement_remaining,cargo_moves)
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, units=(
            replace(rules.units[0], orders=rules.units[0].orders & ~UnitOrder.LOAD), transport_kind))
        shore = game.world.tile_at(13, 9)
        rival = replace(unit, id=3, owner=1, x=13, y=9, transported_by=None)
        game.units.append(rival)
        game.diplomacy.relationships[unit.owner, rival.owner] = Relationship(at_war=True)
        rejected = move_unit(game, unit, shore)
        self.assertEqual((rejected.status, rejected.intent), (MoveStatus.INTERACTION, EntryIntent.NOTICE_AMPHIBIOUS))
        self.assertEqual((unit.transported_by, unit.movement_remaining), (ship.id, cargo_moves))

        rules = game.scenario.rules
        amphibious = replace(rules.units[0], abilities=rules.units[0].abilities | UnitAbility.AMPHIBIOUS)
        game.scenario.rules = replace(rules, units=(amphibious, *rules.units[1:]))
        encounter = move_unit(game, unit, shore)
        self.assertEqual((encounter.status, encounter.intent), (MoveStatus.INTERACTION, EntryIntent.FIGHT))
        self.assertEqual(unit.transported_by, ship.id)
        game.scenario.rules = rules
        game.units.remove(rival)
        landing = move_unit(game, unit, shore)
        self.assertEqual((landing.status, landing.intent), (MoveStatus.MOVED, EntryIntent.UNLOAD))
        self.assertIsNone(unit.transported_by)
        self.assertFalse(unit.fortified)
        self.assertEqual((ship.x,ship.y), (12,8))

    def test_carrier_moves_nested_cargo_from_imported_games(self):
        game, passenger = self.fixture()
        rules = game.scenario.rules
        ship = replace(rules.units[0], domain=UnitDomain.SEA, orders=UnitOrder.UNLOAD, capacity=2)
        aircraft = replace(rules.units[0], domain=UnitDomain.AIR, orders=UnitOrder.UNLOAD, capacity=2)
        game.scenario.rules = replace(rules, units=(rules.units[0], ship, aircraft))
        passenger.x, passenger.y, passenger.transported_by = 11, 9, 2
        carrier = replace(passenger, id=1, prototype=1, transported_by=None)
        helicopter = replace(passenger, id=2, prototype=2, transported_by=1)
        game.units.extend((carrier, helicopter))
        self.change(game, (11, 9), base_terrain=11)
        destination = self.change(game, (12, 8), base_terrain=11)

        self.assertEqual(move_unit(game, carrier, destination).status, MoveStatus.MOVED)
        for unit, parent in ((helicopter, carrier), (passenger, helicopter)):
            self.assertEqual((unit.x, unit.y, unit.transported_by), (12, 8, parent.id))

    def test_land_transport_boards_outside_city_and_carries_passenger(self):
        game, unit = self.fixture()
        rules = game.scenario.rules
        transport_kind = replace(rules.units[0], orders=UnitOrder.UNLOAD, capacity=2)
        game.scenario.rules = replace(rules, units=(*rules.units, transport_kind))
        transport = replace(unit, id=1, prototype=len(rules.units), x=12, y=10)
        game.units.append(transport)

        goal = (14, 10)
        self.assertNotIn((12, 10), find_path(game, unit, game.world.tile_at(*goal)).steps)
        old_route = UnitPath(goal, ((12, 10), goal), True)
        unit.goto_destination = goal
        game.visibility[unit.owner].exploration_targets[unit.id] = goal
        progress = follow_path(game, unit, old_route)
        self.assertTrue(progress.cancelled)
        self.assertEqual(len(progress.moves), 1)
        boarding = progress.moves[0]
        self.assertEqual((boarding.status, boarding.intent), (MoveStatus.MOVED, EntryIntent.LOAD))
        self.assertEqual(unit.transported_by, transport.id)
        self.assertIsNone(unit.goto_destination)
        self.assertNotIn(unit.id, game.visibility[unit.owner].exploration_targets)

        moved = move_unit(game, transport, game.world.tile_at(14, 10))
        self.assertEqual((moved.status, moved.intent), (MoveStatus.MOVED, EntryIntent.MOVE_FREELY))
        self.assertEqual((unit.x, unit.y, unit.transported_by), (14, 10, transport.id))

    def test_path_preserves_exhausted_step_and_resumes(self):
        game, unit = self.fixture()
        unit.movement_remaining = 1
        path = UnitPath((16,10), ((12,10),(14,10),(16,10)),True)
        first = follow_path(game,unit,path)
        self.assertEqual(len(first.moves),1)
        self.assertEqual(first.stopped.status, MoveStatus.EXHAUSTED)
        self.assertEqual(first.remaining.steps,((14,10),(16,10)))
        unit.movement_remaining = 2
        last = follow_path(game,unit,first.remaining)
        self.assertIsNone(last.stopped)
        self.assertEqual(last.remaining.steps,())
        self.assertEqual((unit.x,unit.y),(16,10))

    def test_camp_reward_clears_world_and_remembered_overlay_once(self):
        game, unit = self.fixture()
        camp = self.change(game,(12,10),overlays=Overlay.BARBARIAN_CAMP|Overlay.ROAD)
        game.visibility[1].known_overlays[(12,10)] = camp.overlays
        gold = game.players[unit.owner].gold
        result = move_unit(game,unit,camp)
        self.assertEqual(result.camp_gold,25)
        self.assertTrue(result.camp_cleared)
        self.assertEqual(game.players[unit.owner].gold,gold+25)
        self.assertEqual(game.world.tile_at(12,10).overlays,Overlay.ROAD)
        self.assertEqual(game.visibility[1].known_overlays[(12,10)],Overlay.ROAD)
        self.assertIs(game.scenario.world,game.world)

    def test_camp_clearance_is_reported_with_no_gold_reward(self):
        game, unit = self.fixture()
        camp = self.change(game, (12, 10), overlays=Overlay.BARBARIAN_CAMP)
        result = move_unit(game, unit, camp, camp_gold=0)
        self.assertTrue(result.camp_cleared)
        self.assertEqual(result.camp_gold, 0)

    def test_route_uses_camp_reward_from_json_rules(self):
        game, unit = self.fixture()
        self.change(game, (12, 10), overlays=Overlay.BARBARIAN_CAMP)
        ruleset = load_ruleset(Path(__file__).resolve().parents[1] / 'C7')
        object_field(ruleset, 'rules')['barbarianCampGold'] = 40
        game.scenario.rules = replace(game.scenario.rules, global_rules=(decode_global_rules(ruleset),))
        player = game.players[unit.owner]
        gold_before = player.gold

        path = UnitPath((12, 10), ((12, 10),), True)
        progress = follow_path(game, unit, path)

        self.assertEqual(progress.moves[0].camp_gold, 40)
        self.assertEqual(player.gold, gold_before + 40)

    def test_contact_is_mutual_and_preserves_existing_war(self):
        game, unit = self.fixture()
        game.units.append(replace(unit,id=1,owner=1,x=14))
        game.players[unit.owner].contacts.discard(1)
        game.players[1].contacts.discard(unit.owner)
        game.diplomacy.relationships[unit.owner,1] = Relationship(at_war=True)
        game.diplomacy.relationships.pop((1, unit.owner), None)
        result = move_unit(game,unit,game.world.tile_at(12,10))
        self.assertEqual(result.contacts,(1,))
        self.assertIn(unit.owner,game.players[1].contacts)
        self.assertIn(1,game.players[unit.owner].contacts)
        self.assertTrue(game.diplomacy.at_war(unit.owner,1))
        self.assertTrue(game.diplomacy.at_war(1, unit.owner))

    def test_first_contact_records_standing_peace_on_both_sides(self):
        game, unit = self.fixture()
        game.units.append(replace(unit, id=1, owner=1, x=14))
        for left, right in ((unit.owner, 1), (1, unit.owner)):
            game.players[left].contacts.discard(right)
            game.diplomacy.relationships.pop((left, right), None)

        result = move_unit(game, unit, game.world.tile_at(12, 10))

        self.assertEqual(result.contacts, (1,))
        for pair in ((unit.owner, 1), (1, unit.owner)):
            self.assertEqual(game.diplomacy.relationships[pair].deals, [INITIAL_PEACE])
