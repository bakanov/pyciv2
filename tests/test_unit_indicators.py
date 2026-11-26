from dataclasses import replace
import unittest

from openciv3.unit_indicators import indicators
from openciv3.unit_turns import max_hit_points
import test_combat_strength


class UnitIndicatorTests(unittest.TestCase):
    def fixture(self):
        return test_combat_strength.CombatStrengthTests().fixture()

    def test_health_damage_fortification_and_zoom(self):
        game,unit = self.fixture()
        unit.hit_points = 1
        unit.fortified = True
        status = indicators(game,unit,100,100,1,1)
        self.assertEqual(len(status.health),1)
        self.assertEqual(status.health_color,(255,0,0))
        self.assertIsNotNone(status.fortified)
        self.assertEqual(status.background[2],2)
        self.assertEqual(indicators(game,unit,100,100,.5,1).background[2],2)
        self.assertEqual(indicators(game,unit,100,100,2,1).background[2],4)
        unit.hit_points = max_hit_points(game,unit)
        self.assertEqual(indicators(game,unit,100,100,1,1).health_color,(0,255,0))
        with self.assertRaises(ValueError):
            indicators(game,unit,100,100,0,1)

    def test_movement_led_states_and_foreign_units(self):
        game,unit = self.fixture()
        unit.owner = game.human_player
        for remaining,source_x in ((game.scenario.rules.units[unit.prototype].movement,1),(.5,15),(0,29)):
            unit.movement_remaining = remaining
            self.assertEqual(indicators(game,unit,0,0,1,1).movement_source,(source_x,1,6,6))
        unit.owner = 0
        self.assertIsNone(indicators(game,unit,0,0,1,1).movement)

    def test_stack_count_caps_and_foreign_city_privacy(self):
        game,unit = self.fixture()
        unit.owner = game.human_player
        self.assertEqual(len(indicators(game,unit,0,0,1,20).stack),8)
        self.assertEqual(indicators(game,unit,0,0,1,1).stack,())
        unit.x,unit.y = game.cities[0].x,game.cities[0].y
        unit.owner = 0
        status = indicators(game,unit,0,0,1,20)
        self.assertEqual(status.stack,())
        self.assertIsNotNone(status.background)

    def test_noncombat_unit_has_movement_but_no_health_bar(self):
        game,unit = self.fixture()
        rules = game.scenario.rules
        game.scenario.rules = replace(rules,units=(replace(rules.units[0],attack=0,defense=0),))
        unit.owner = game.human_player
        status = indicators(game,unit,100,100,1,1)
        self.assertIsNone(status.background)
        self.assertEqual(status.health,())
        self.assertEqual(status.movement,(72,68,6,6))
