from random import Random
import unittest

from openciv3.human_economy import HumanEconomy
from openciv3.turn_controller import TurnController
import test_research


class HumanEconomyTests(unittest.TestCase):
    def fixture(self):
        game,player = test_research.ResearchTests().fixture()
        player.skip_first_turn = False
        player.has_played_current_turn = False
        controller = TurnController(game,Random(1))
        controller.advance()
        return game,player,HumanEconomy(controller)

    def test_rates_preserve_total_and_do_not_advance_treasury(self):
        game,player,controls = self.fixture()
        request = controls.open()
        gold = player.gold
        controls.apply(request,6,3)
        self.assertEqual((player.science_rate,player.luxury_rate,player.tax_rate),(6,3,1))
        self.assertEqual(player.gold,gold)
        self.assertEqual(game.turn,0)
        game.validate()

    def test_invalid_rates_and_stale_dialog_do_not_mutate(self):
        game,player,controls = self.fixture()
        request = controls.open()
        before = player.science_rate,player.luxury_rate,player.tax_rate
        for science,luxury in ((11,0),(-1,0),(8,3),(0,-1)):
            with self.assertRaises(ValueError): controls.apply(request,science,luxury)
            self.assertEqual((player.science_rate,player.luxury_rate,player.tax_rate),before)
        controls.apply(request,6,3)
        with self.assertRaises(ValueError): controls.apply(request,5,0)
        self.assertEqual(player.science_rate,6)

    def test_forecast_reflects_science_and_taxes(self):
        game,player,controls = self.fixture()
        controls.apply(controls.open(),0,0)
        taxes = controls.forecast(controls.open())
        controls.apply(controls.open(),10,0)
        science = controls.forecast(controls.open())
        self.assertGreater(science.beakers,taxes.beakers)
        self.assertGreater(taxes.net_gold,science.net_gold)

    def test_turn_guard(self):
        game,player,controls = self.fixture()
        request = controls.open()
        controls.controller.end_human_turn(turn=game.turn)
        with self.assertRaises(ValueError): controls.apply(request,4,2)
        with self.assertRaises(ValueError): controls.open()
