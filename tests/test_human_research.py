from random import Random
import unittest

from openciv3.human_research import HumanResearch
from openciv3.turn_controller import TurnController
import test_research


class HumanResearchTests(unittest.TestCase):
    def fixture(self):
        game,player = test_research.ResearchTests().fixture()
        player.skip_first_turn = False
        player.has_played_current_turn = False
        controller = TurnController(game,Random(1))
        controller.advance()
        return game,player,HumanResearch(controller)

    def test_dependent_target_queues_prerequisites_and_preserves_unchanged_progress(self):
        game,player,controls = self.fixture()
        request = controls.open()
        self.assertEqual(controls.options(request),(0,1,3))
        controls.choose(request,1)
        self.assertEqual(player.research_queue,[0,1])
        self.assertEqual(player.researching,0)
        player.beakers,player.turns_researched = 20,2
        controls.choose(request,1)
        self.assertEqual((player.beakers,player.turns_researched),(20,2))

    def test_new_target_resets_investment_but_locked_target_does_not(self):
        game,player,controls = self.fixture()
        request = controls.open()
        controls.choose(request,0)
        player.beakers = 20
        with self.assertRaises(ValueError): controls.choose(request,2)
        self.assertEqual(player.beakers,20)
        controls.choose(request,3)
        self.assertEqual((player.researching,player.beakers),(3,0))

    def test_turn_prompt_filters_prerequisites_and_automatic_research_prefers_queue(self):
        game, player, controls = self.fixture()
        cities = game.cities
        game.cities = []
        self.assertFalse(controls.prepare_prompt(enabled=False))
        self.assertIsNone(player.researching)
        game.cities = cities
        self.assertTrue(controls.prepare_prompt(enabled=True))
        self.assertEqual(controls.immediate_options(controls.open()), [3, 0])
        player.research_queue = [0, 1]
        self.assertEqual(controls.immediate_options(controls.open()), [0, 3])
        self.assertFalse(controls.prepare_prompt(enabled=False))
        self.assertEqual((player.researching, player.research_queue), (0, [0, 1]))
        player.free_technologies = 1
        self.assertTrue(controls.prepare_prompt(enabled=False))
        self.assertEqual(player.free_technologies, 1)

    def test_free_discovery_bypasses_prerequisites_and_stale_mode_rejected(self):
        game,player,controls = self.fixture()
        request = controls.open()
        player.free_technologies = 1
        with self.assertRaises(ValueError): controls.choose(request,0)
        free = controls.open()
        controls.choose(free,1)
        self.assertIn(1,player.known_technologies)
        self.assertNotIn(0,player.known_technologies)
        self.assertEqual(player.free_technologies,0)
        with self.assertRaises(ValueError): controls.choose(free,3)

    def test_stale_turn_and_known_technology_rejected(self):
        game,player,controls = self.fixture()
        request = controls.open()
        player.known_technologies.add(0)
        with self.assertRaises(ValueError): controls.choose(request,0)
        controls.controller.end_human_turn(turn=game.turn)
        with self.assertRaises(ValueError): controls.choose(request,3)
