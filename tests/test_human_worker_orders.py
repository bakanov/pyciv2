from dataclasses import replace
from random import Random
import unittest

from openciv3.human_units import HumanUnits
from openciv3.turn_controller import TurnController
from openciv3.worker_jobs import advance_worker
from openciv3.world import Overlay
import test_worker_jobs


class HumanWorkerOrderTests(unittest.TestCase):
    def fixture(self):
        game,unit = test_worker_jobs.WorkerJobTests().fixture()
        game.human_player = unit.owner
        player = game.players[unit.owner]
        player.human = True
        player.skip_first_turn = False
        player.has_played_current_turn = False
        controller = TurnController(game,Random(1))
        controller.advance()
        controls = HumanUnits(controller,unit.id)
        return game,unit,controls

    def test_available_job_duration_assignment_and_completion(self):
        game,unit,controls = self.fixture()
        choices = controls.worker_choices()
        self.assertEqual([(choice.job,choice.turns) for choice in choices],[(0,3)])
        controls.work(0)
        self.assertEqual(unit.worker_job,0)
        self.assertEqual(unit.movement_remaining,0)
        self.assertEqual(controls.worker_choices(),())
        for _ in range(3):
            advance_worker(game,unit)
        self.assertIsNone(unit.worker_job)
        self.assertTrue(game.world.tile_at(unit.x,unit.y).overlays & Overlay.ROAD)

    def test_stale_or_invalid_job_keeps_existing_work(self):
        game,unit,controls = self.fixture()
        controls.work(0)
        advance_worker(game,unit)
        before = unit.worker_job,unit.worker_progress
        for job in (-1,0,100):
            with self.assertRaises(ValueError): controls.work(job)
        self.assertEqual((unit.worker_job,unit.worker_progress),before)
        controls.wake()
        self.assertIsNone(unit.worker_job)
        self.assertEqual(unit.worker_progress,0)

    def test_wrong_turn_transport_and_unsupported_effects_not_offered(self):
        game,unit,controls = self.fixture()
        unit.transported_by = 100
        self.assertEqual(controls.worker_choices(),())
        unit.transported_by = None
        rules = game.scenario.rules
        game.scenario.rules = replace(rules,worker_jobs=(replace(rules.worker_jobs[0],order='PlantForest'),))
        self.assertEqual(controls.worker_choices(),())
        game.scenario.rules = rules
        controls.controller.end_human_turn(turn=game.turn)
        self.assertEqual(controls.worker_choices(),())
        with self.assertRaises(ValueError): controls.work(0)

    def test_stop_quote_preserves_work_and_confirmation_preserves_movement(self):
        game,unit,controls = self.fixture()
        controls.work(0)
        advance_worker(game,unit)
        before = unit.worker_job,unit.worker_progress,unit.movement_remaining
        request = controls.request_stop_work()
        self.assertEqual(request.job,0)
        self.assertEqual(request.progress,unit.worker_progress)
        self.assertEqual(request.turns,2)
        self.assertEqual((unit.worker_job,unit.worker_progress,unit.movement_remaining),before)
        controls.confirm_stop_work(request)
        self.assertIsNone(unit.worker_job)
        self.assertEqual(unit.worker_progress,0)
        self.assertEqual(unit.movement_remaining,before[2])
        with self.assertRaises(ValueError): controls.confirm_stop_work(request)

    def test_changed_job_progress_position_or_selection_rejects_stop(self):
        for change in ('progress','position','selection','job'):
            game,unit,controls = self.fixture()
            controls.work(0)
            request = controls.request_stop_work()
            if change == 'progress': advance_worker(game,unit)
            elif change == 'position': unit.x += 2
            elif change == 'selection': controls.selected = None
            else: unit.worker_job = None
            before = unit.worker_job,unit.worker_progress
            with self.assertRaises(ValueError): controls.confirm_stop_work(request)
            self.assertEqual((unit.worker_job,unit.worker_progress),before)

    def test_stop_requires_current_turn_and_owned_living_worker(self):
        for change in ('turn','owner','removed'):
            game,unit,controls = self.fixture()
            controls.work(0)
            request = controls.request_stop_work()
            if change == 'turn': controls.controller.end_human_turn(turn=game.turn)
            elif change == 'owner': unit.owner = 0
            else: game.units.remove(unit)
            with self.assertRaises(ValueError): controls.confirm_stop_work(request)
            self.assertEqual(unit.worker_job,0)
