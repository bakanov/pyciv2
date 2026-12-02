from dataclasses import replace
import json
from pathlib import Path
from random import Random
import unittest

from civ3_ai.worker_ai import improvement_score, choose_improvement, plan_worker, advance_worker_plan, WorkerPlan
from openciv3.human_units import HumanUnits
from openciv3.json_rules import decode_foundational_rules
from openciv3.pathfinding import find_path
from openciv3.turn_controller import TurnController
from openciv3.unit_rules import UnitOrder
from openciv3.rules import ImprovementYields, WorkerEffect, WorkerJob, WorkerValidator, ResourceKind, Yield
from openciv3.world import Overlay
from openciv3.worker_jobs import advance_worker
from openciv3.worker_rules import can_work
import test_worker_jobs
import test_pathfinding


class WorkerAITests(unittest.TestCase):
    def fixture(self):
        game,unit = test_worker_jobs.WorkerJobTests().fixture()
        rules = game.scenario.rules
        jobs = ('Build Road','Build Mine','Irrigate','Build Railroad','Clear Forest','Clear Wetlands')
        game.scenario.rules = replace(rules,worker_jobs=tuple(WorkerJob(name,'',6,-1,(),name) for name in jobs),
            terrains=tuple(replace(t,mining_bonus=1,irrigation_bonus=1,road_bonus=1) for t in rules.terrains))
        game.ownership[(12,10)] = game.cities[0].id
        return game,unit

    def test_lua_scores_and_despotism_heuristics(self):
        game,unit = self.fixture()
        governments = list(game.scenario.rules.governments)
        index = game.players[unit.owner].government
        governments[index] = replace(governments[index],tile_penalty=True)
        game.scenario.rules = replace(game.scenario.rules,governments=tuple(governments))
        tile = game.world.tile_at(12,10)
        self.assertEqual(improvement_score(game,unit.owner,replace(tile,overlay_terrain=2),2),0)
        self.assertEqual(improvement_score(game,unit.owner,replace(tile,overlay_terrain=1),1),0)
        self.assertEqual(improvement_score(game,unit.owner,tile,3),10)
        self.assertEqual(improvement_score(game,unit.owner,tile,4),2)
        game.cleared_forests.add((12,10))
        self.assertEqual(improvement_score(game,unit.owner,tile,4),0)
        self.assertEqual(improvement_score(game,unit.owner,tile,5),3)

    def test_worker_scoring_and_eligibility_use_configured_yields(self):
        game, unit = self.fixture()
        tile = game.world.tile_at(12, 10)
        rules = game.scenario.rules
        terrains = list(rules.terrains)
        values = ImprovementYields(Yield(1, 2, 3), Yield(1, 0, 2), Yield(1, 2, 3), Yield(0, 0, 0))
        terrains[tile.overlay_terrain] = replace(terrains[tile.overlay_terrain], improvement_yields=values)
        game.scenario.rules = replace(rules, terrains=tuple(terrains))
        self.assertEqual(improvement_score(game, unit.owner, tile, 0), 14)
        self.assertFalse(can_work(game, unit, 1))

    def test_resource_road_bonus_requires_knowledge(self):
        game,unit = self.fixture()
        resource = replace(game.scenario.rules.resources[0],kind=ResourceKind.STRATEGIC,prerequisite=999)
        game.scenario.rules = replace(game.scenario.rules,resources=(resource,))
        tile = replace(game.world.tile_at(12,10),resource=0)
        self.assertEqual(improvement_score(game,unit.owner,tile,0),1)
        game.players[unit.owner].known_technologies.add(999)
        self.assertEqual(improvement_score(game,unit.owner,tile,0),21)

    def test_json_can_override_the_score_for_a_worker_order(self):
        game, unit = self.fixture()
        path = Path(__file__).resolve().parents[1] / 'C7/GameModes/civ3/ruleset.json'
        root = json.loads(path.read_text(encoding='utf-8'))
        road = next(job for job in root['terraForms'] if job['uiAction'] == 'unit_build_road')
        road['aiScore'] = 'terraforms.ai_score.railroad'
        road['improvement'] = 'railroad'
        road['validators'] = ['terraforms.validators.clear_forest']
        road['effects'] = ['terraforms.effects.clear_wetlands']
        jobs = decode_foundational_rules(root).workers
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, worker_jobs=jobs)
        index = next(i for i, job in enumerate(jobs) if job.order == 'BuildRoad')
        tile = game.world.tile_at(12, 10)
        self.assertEqual(improvement_score(game, unit.owner, tile, index), 10)
        self.assertEqual(jobs[index].validators, (WorkerValidator.CLEAR_FOREST,))
        self.assertEqual(jobs[index].effects, (WorkerEffect.CLEAR_WETLANDS,))
        self.assertEqual(jobs[index].improvement, Overlay.RAILROAD)
        self.assertFalse(can_work(game, unit, index, tile))

    def test_unowned_tiles_only_get_roads(self):
        game,unit = self.fixture()
        game.ownership.clear()
        tile = game.world.tile_at(12,10)
        self.assertEqual(choose_improvement(game,unit,tile),0)
        self.assertIsNone(choose_improvement(game,unit,replace(tile,overlays=Overlay.ROAD)))
        self.assertIsNone(choose_improvement(game,unit,replace(tile,base_terrain=11)))

    def test_json_units_keep_exact_job_ids_for_shared_orders(self):
        game, unit = self.fixture()
        path = Path(__file__).resolve().parents[1] / 'C7/GameModes/civ3/ruleset.json'
        root = json.loads(path.read_text(encoding='utf-8'))
        road = next(job for job in root['terraForms'] if job['uiAction'] == 'unit_build_road')
        root['terraForms'].append(dict(road, id='Extra Road'))
        decoded = decode_foundational_rules(root)
        regular = next(index for index, job in enumerate(decoded.workers) if job.order == 'BuildRoad')
        duplicate = len(decoded.workers) - 1
        worker = next(kind for kind in decoded.units if kind.name == 'Worker')
        self.assertIn(regular, worker.worker_jobs)
        self.assertNotIn(duplicate, worker.worker_jobs)
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, worker_jobs=decoded.workers, units=(worker,))
        self.assertTrue(can_work(game, unit, regular))
        self.assertFalse(can_work(game, unit, duplicate))

    def test_planner_selects_worked_tile_and_starts_real_job(self):
        game,unit = self.fixture()
        game.cities[0].residents[0].tile_worked = (12,10)
        plan = plan_worker(game,unit)
        self.assertEqual(plan.path.destination,(12,10))
        result = advance_worker_plan(game,unit,plan,rng=Random(0))
        self.assertIsNotNone(result.started_job)
        self.assertEqual(unit.worker_job,result.started_job)
        self.assertEqual(unit.movement_remaining,0)
        advance_worker(game,unit)
        self.assertGreater(unit.worker_progress,0)

    def test_unreachable_worked_tile_does_not_block_reachable_job(self):
        game, unit = self.fixture()
        game.players[unit.owner].human = False
        unit.x, unit.y = (10, 10)
        city = game.cities[0]
        for resident in city.residents:
            resident.tile_worked = None
        city.residents[0].tile_worked = (12, 10)
        game.ownership = {(12, 10): city.id, (14, 10): city.id}
        helper = test_pathfinding.PathfindingTests()
        helper.change(game, (10, 10), continent=0)
        helper.change(game, (12, 10), continent=1)
        helper.change(game, (14, 10), continent=0)
        self.assertEqual(plan_worker(game, unit).path.destination, (14, 10))

    def test_human_automation_starts_work_and_disabling_preserves_it(self):
        game, unit = self.fixture()
        game.cities[0].residents[0].tile_worked = (12, 10)
        rules = game.scenario.rules
        prototype = rules.units[unit.prototype]
        game.scenario.rules = replace(
            rules, units=(replace(prototype, orders=prototype.orders | UnitOrder.AUTOMATE),))
        player = game.players[unit.owner]
        player.skip_first_turn = False
        player.has_played_current_turn = False
        controller = TurnController(game, Random(0))
        controller.advance()
        controls = HumanUnits(controller)
        controls.select_tile(unit.x, unit.y)

        self.assertEqual(controls.toggle_worker_automation(), 'Worker automated')
        job = unit.worker_job
        self.assertIsNotNone(job)
        self.assertNotIn(unit, controls.available_units())
        advance_worker(game, unit)
        progress = unit.worker_progress

        self.assertEqual(controls.toggle_worker_automation(), 'Worker automation stopped')
        self.assertFalse(unit.automating)
        self.assertEqual((unit.worker_job, unit.worker_progress), (job, progress))

    def test_human_automation_builds_road_en_route_and_keeps_destination(self):
        game, unit = self.fixture()
        city = game.cities[0]
        destination = (16, 10)
        for resident in city.residents:
            resident.tile_worked = None
        city.residents[0].tile_worked = destination
        game.ownership = {destination: city.id}
        rules = game.scenario.rules
        kind = rules.units[unit.prototype]
        game.scenario.rules = replace(rules, units=(replace(kind, orders=kind.orders | UnitOrder.AUTOMATE),))
        game.players[unit.owner].skip_first_turn = False
        game.players[unit.owner].has_played_current_turn = False
        controller = TurnController(game, Random(0))
        controller.advance()
        controls = HumanUnits(controller, selected=unit.id)

        self.assertEqual(controls.toggle_worker_automation(), 'Worker automated')
        self.assertEqual((unit.x, unit.y, unit.worker_job), (12, 10, 0))
        self.assertEqual(controller.ai.plans[unit.id].path.destination, destination)
        for _ in range(3):
            advance_worker(game, unit)
        self.assertTrue(game.world.tile_at(12, 10).overlays & Overlay.ROAD)

        closer = (14, 10)
        city.residents[0].tile_worked = closer
        game.ownership[closer] = city.id
        unit.movement_remaining = 1
        self.assertEqual(plan_worker(game, unit).path.destination, closer)
        controls.continue_automated_work(unit)

        self.assertEqual((unit.x, unit.y), closer)
        self.assertEqual(controller.ai.plans[unit.id].path.destination, destination)

    def test_worker_roads_en_route_then_moves(self):
        game,unit = self.fixture()
        game.ownership.clear()
        path = find_path(game,unit,game.world.tile_at(16,10))
        plan = WorkerPlan(path,0)
        first = advance_worker_plan(game,unit,plan,rng=Random(0))
        self.assertEqual(first.started_job,0)
        for _ in range(3):
            advance_worker(game,unit)
        self.assertTrue(game.world.tile_at(12,10).overlays & Overlay.ROAD)
        unit.movement_remaining = 1
        second = advance_worker_plan(game,unit,plan,rng=Random(0))
        self.assertIsNotNone(second.movement)
        self.assertEqual((unit.x,unit.y),path.steps[0])

    def test_completed_destination_job_retires_plan(self):
        game,unit = self.fixture()
        path = find_path(game,unit,game.world.tile_at(12,10))
        test_pathfinding.PathfindingTests().change(game,(12,10),overlays=Overlay.ROAD)
        self.assertIsNone(advance_worker_plan(game,unit,WorkerPlan(path,0),rng=Random(0)).plan)
