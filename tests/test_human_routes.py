from dataclasses import replace
import unittest

from openciv3.unit_turns import begin_unit_turn
from openciv3.world import Overlay
import test_human_units


class HumanRouteTests(unittest.TestCase):
    def fixture(self):
        game,unit,controls = test_human_units.HumanUnitTests().fixture()
        rules = game.scenario.rules
        game.scenario.rules = replace(rules,units=(replace(rules.units[0],movement=1),))
        game.world = replace(game.world,tiles=tuple(replace(tile,overlays=Overlay(0)) for tile in game.world.tiles))
        game.scenario.world = game.world
        unit.movement_remaining = 1
        controls.continue_routes()
        return game,unit,controls

    def next_turn(self,game,unit,controls):
        controls.controller.end_human_turn(turn=game.turn)
        game.turn += 1
        game.players[game.human_player].has_played_current_turn = False
        begin_unit_turn(game,unit)
        controls.controller.advance()

    def test_destination_survives_turns_and_clears_on_arrival(self):
        game,unit,controls = self.fixture()
        result = controls.move_to(18,10)
        self.assertTrue(result.moves)
        self.assertEqual(unit.goto_destination,(18,10))
        for _ in range(5):
            self.next_turn(game,unit,controls)
            controls.continue_routes()
            before = unit.x,unit.y,unit.movement_remaining
            self.assertEqual(controls.continue_routes(),())
            self.assertEqual((unit.x,unit.y,unit.movement_remaining),before)
            if unit.goto_destination is None: break
        self.assertEqual((unit.x,unit.y),(18,10))
        self.assertIsNone(unit.goto_destination)

    def test_manual_wake_and_skip_cancel_destination(self):
        for order in ('wake','skip'):
            game,unit,controls = self.fixture()
            controls.move_to(18,10)
            getattr(controls,order)()
            self.assertIsNone(unit.goto_destination)
            before = unit.x,unit.y
            self.next_turn(game,unit,controls)
            self.assertEqual(controls.continue_routes(),())
            self.assertEqual((unit.x,unit.y),before)

    def test_changed_destination_terrain_interrupts_route(self):
        game,unit,controls = self.fixture()
        controls.move_to(18,10)
        game.world = replace(game.world,tiles=tuple(replace(tile,base_terrain=11,overlay_terrain=11)
            if (tile.x,tile.y)==(18,10) else tile for tile in game.world.tiles))
        game.scenario.world = game.world
        self.next_turn(game,unit,controls)
        result = controls.continue_routes()
        self.assertEqual(len(result),1)
        self.assertIsNotNone(result[0][1].stopped)
        self.assertIsNone(unit.goto_destination)
        self.assertNotEqual((unit.x,unit.y),(18,10))

    def test_route_continuation_rejected_outside_human_turn(self):
        game,unit,controls = self.fixture()
        controls.move_to(18,10)
        controls.controller.end_human_turn(turn=game.turn)
        with self.assertRaises(ValueError): controls.continue_routes()
        self.assertEqual(unit.goto_destination,(18,10))

    def test_turn_start_selects_idle_unit_after_route_continuation(self):
        game,unit,controls = self.fixture()
        second = replace(unit,id=100)
        game.units.append(second)
        controls.move_to(18,10)
        before = unit.x,unit.y
        self.next_turn(game,unit,controls)
        controls.continue_routes()
        self.assertNotEqual((unit.x,unit.y),before)
        self.assertIs(controls.begin_turn(),second)
        self.assertEqual(unit.goto_destination,(18,10))
