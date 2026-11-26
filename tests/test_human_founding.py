from dataclasses import replace
from random import Random
import unittest

from openciv3.human_units import HumanUnits
from openciv3.turn_controller import TurnController
import test_city_founding


class HumanFoundingTests(unittest.TestCase):
    def fixture(self):
        game,unit = test_city_founding.CityFoundingTests().fixture()
        game.human_player = unit.owner
        player = game.players[unit.owner]
        player.human = True
        player.skip_first_turn = False
        player.has_played_current_turn = False
        civs = list(game.scenario.civilizations)
        civs[unit.owner] = replace(civs[unit.owner],city_names=('First', 'Second'))
        game.scenario.civilizations = tuple(civs)
        controller = TurnController(game,Random(1))
        controller.advance()
        return game,unit,HumanUnits(controller,unit.id)

    def test_request_does_not_mutate_and_confirm_consumes_settler(self):
        game,unit,controls = self.fixture()
        request = controls.request_founding()
        self.assertEqual(request.suggested_name,'First')
        self.assertEqual(game.cities,[])
        self.assertIn(unit,game.units)
        city = controls.confirm_founding(request,'  Custom City  ')
        self.assertEqual(city.name,'Custom City')
        self.assertNotIn(unit,game.units)
        self.assertIsNone(controls.selected)
        game.validate()
        with self.assertRaises(ValueError): controls.confirm_founding(request,'Duplicate')

    def test_blank_name_keeps_request_usable(self):
        game,unit,controls = self.fixture()
        request = controls.request_founding()
        with self.assertRaises(ValueError): controls.confirm_founding(request,'  ')
        self.assertIn(unit,game.units)
        self.assertEqual(game.cities,[])
        self.assertEqual(controls.confirm_founding(request,'First').name,'First')

    def test_stale_location_selection_turn_and_exhaustion_rejected(self):
        for change in ('location','selection','turn','movement','transport'):
            with self.subTest(change=change):
                game,unit,controls = self.fixture()
                request = controls.request_founding()
                if change == 'location': unit.x += 2
                elif change == 'selection': controls.selected = None
                elif change == 'turn': controls.controller.end_human_turn(turn=game.turn)
                elif change == 'movement': unit.movement_remaining = 0
                else: unit.transported_by = 100
                with self.assertRaises(ValueError): controls.confirm_founding(request,'Rejected')
                self.assertEqual(game.cities,[])
                self.assertIn(unit,game.units)
