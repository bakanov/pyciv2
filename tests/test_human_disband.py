from dataclasses import replace
import unittest

from openciv3.unit_rules import UnitOrder
import test_human_units


class HumanDisbandTests(unittest.TestCase):
    def fixture(self):
        game,unit,controls = test_human_units.HumanUnitTests().fixture()
        rules = game.scenario.rules
        game.scenario.rules = replace(rules,units=(replace(rules.units[0],orders=UnitOrder.DISBAND,shield_cost=13),))
        city = game.cities[0]
        unit.x,unit.y = city.x,city.y
        city.select_unit(0)
        return game,unit,controls,city

    def test_quote_is_read_only_and_confirmation_rewards_and_clears_selection(self):
        game,unit,controls,city = self.fixture()
        before = city.shields_stored
        quote = controls.request_disband()
        self.assertEqual(quote.shields,3)
        self.assertFalse(quote.eliminates)
        self.assertIn(unit,game.units)
        self.assertEqual(city.shields_stored,before)
        result = controls.confirm_disband(quote)
        self.assertIn(unit.id,result.removed)
        self.assertEqual(city.shields_stored,before+3)
        self.assertIsNone(controls.selected)
        with self.assertRaises(ValueError): controls.confirm_disband(quote)

    def test_stale_location_reward_and_turn_reject_without_removal(self):
        for change in ('location','reward','turn'):
            game,unit,controls,city = self.fixture()
            quote = controls.request_disband()
            if change == 'location': unit.x += 2
            elif change == 'reward':
                from openciv3.inflows import Inflow
                city.select_inflow(Inflow.WEALTH)
            else: controls.controller.end_human_turn(turn=game.turn)
            with self.assertRaises(ValueError): controls.confirm_disband(quote)
            self.assertIn(unit,game.units)

    def test_cargo_and_elimination_in_quote(self):
        game,unit,controls,city = self.fixture()
        cargo = replace(unit,id=100,transported_by=unit.id)
        game.units.append(cargo)
        quote = controls.request_disband()
        self.assertEqual(quote.cargo,(100,))
        game.cities.clear()
        quote = controls.request_disband()
        self.assertTrue(quote.eliminates)
        result = controls.confirm_disband(quote)
        self.assertEqual(set(result.removed),{unit.id,100})
        self.assertTrue(game.players[unit.owner].defeated)

    def test_missing_capability_rejected(self):
        game,unit,controls,city = self.fixture()
        rules = game.scenario.rules
        game.scenario.rules = replace(rules,units=(replace(rules.units[0],orders=UnitOrder(0)),))
        with self.assertRaises(ValueError): controls.request_disband()
