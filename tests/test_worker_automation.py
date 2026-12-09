from dataclasses import replace
from random import Random
import unittest

from openciv3.diplomacy import Relationship
from openciv3.human_units import HumanUnits
from openciv3.rules import ImprovementYields, WorkerJob, Yield
from openciv3.savegame import dumps, loads
from openciv3.turn_controller import TurnController
from openciv3.unit_turns import begin_unit_turn
from openciv3.visibility import update_visibility
from openciv3.worker_automation import plan_automated_work
from openciv3.worker_jobs import advance_worker
from openciv3.worker_rules import can_work
from openciv3.world import Overlay

import test_worker_ai


CAPITAL, NEAR, FAR = (6, 10), (10, 10), (16, 10)
NEAR_ROAD, FAR_ROADS = (8, 10), ((12, 10), (14, 10))
STRONG_FARM, WEAK_FARM, MINE = (10, 8), (6, 8), (7, 11)
SPUR, OUTSIDE = (14, 12), (14, 16)
ROAD, IRRIGATION, MINING, PAVING, RAIL = range(5)


def surface_at(game, points, surface):
    game.world = replace(game.world, tiles=tuple(
        replace(tile, overlays=surface) if (tile.x, tile.y) in points else tile for tile in game.world.tiles))
    game.scenario.world = game.world


def corridor_fixture():
    game, worker = test_worker_ai.WorkerAITests().fixture()
    rules = game.scenario.rules
    jobs = tuple(WorkerJob(name, '', 6, -1, (), name) for name in (
        'Build Road', 'Irrigate', 'Build Mine', 'Build Cobblestone Road', 'Build Railroad'))
    zero = Yield(0, 0, 0)
    food_bonuses = (0, 1, 2, 0)
    terrains = tuple(replace(terrain, movement_cost=1, yields=Yield(1, 0, 0),
                             improvement_yields=ImprovementYields(Yield(food_bonuses[index], 0, 0),
                                                                 Yield(0, 2 if index == 3 else 0, 0), zero, zero))
                     if index < len(food_bonuses) else terrain for index, terrain in enumerate(rules.terrains))
    governments = tuple(replace(government, tile_penalty=False) for government in rules.governments)
    game.scenario.rules = replace(rules, worker_jobs=jobs, terrains=terrains, governments=governments)

    city = game.cities[0]
    nearby = replace(city, id=game.allocate_city_id(), x=NEAR[0], y=NEAR[1], name='Near', capital=False)
    distant = replace(city, id=game.allocate_city_id(), x=FAR[0], y=FAR[1], name='Far', capital=False)
    city.x, city.y = CAPITAL
    for town, worked in ((city, WEAK_FARM), (nearby, STRONG_FARM), (distant, SPUR)):
        town.residents = [replace(city.residents[0], city=town.id, tile_worked=worked)]
    game.cities = [city, nearby, distant]
    game.ownership = {CAPITAL: city.id, NEAR: nearby.id, FAR: distant.id,
                      MINE: city.id, WEAK_FARM: city.id, STRONG_FARM: nearby.id, SPUR: distant.id, OUTSIDE: distant.id}
    water_sources = {(6, 6), (10, 6)}
    land = {CAPITAL, NEAR, FAR, NEAR_ROAD, *FAR_ROADS, STRONG_FARM, WEAK_FARM,
            MINE, SPUR, (14, 14), OUTSIDE, *water_sources}
    crops = {STRONG_FARM: 2, WEAK_FARM: 1, MINE: 3, OUTSIDE: 3}
    game.world = replace(game.world, tiles=tuple(
        replace(tile, base_terrain=crops.get((tile.x, tile.y), 0 if (tile.x, tile.y) in land else 11),
                overlay_terrain=crops.get((tile.x, tile.y), 0 if (tile.x, tile.y) in land else 11),
                resource=-1, river_connections=0, bonuses=0,
                overlays=Overlay.IRRIGATION if (tile.x, tile.y) in water_sources else
                Overlay.ROAD if (tile.x, tile.y) == SPUR else Overlay(0))
        for tile in game.world.tiles))
    game.scenario.world = game.world
    worker.x, worker.y = OUTSIDE
    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                        game.ownership, game.visibility)
    player = game.players[worker.owner]
    player.skip_first_turn = False
    player.has_played_current_turn = False
    controller = TurnController(game, Random(0))
    controller.advance()
    return game, worker, HumanUnits(controller, selected=worker.id)


class WorkerAutomationTests(unittest.TestCase):
    def test_completes_the_five_priorities_and_fortifies_at_the_capital(self):
        game, worker, controls = corridor_fixture()
        finished = []
        self.assertEqual(controls.toggle_worker_automation(report_job=finished.append), 'Worker automated')
        self.assertEqual(controls.controller.ai.plans[worker.id].path.destination, NEAR_ROAD)
        for _ in range(90):
            completion = advance_worker(game, worker)
            if completion is not None:
                finished.append(completion)
            begin_unit_turn(game, worker)
            controls.continue_automated_work(worker, report_job=finished.append)
            if worker.fortified:
                break

        events = [(item.job, item.point) for item in finished]
        self.assertEqual(events[:3], [(ROAD, point) for point in (NEAR_ROAD, *FAR_ROADS)])
        self.assertEqual(events[3:9], [(ROAD, STRONG_FARM), (IRRIGATION, STRONG_FARM),
                                       (ROAD, WEAK_FARM), (IRRIGATION, WEAK_FARM), (ROAD, MINE), (MINING, MINE)])
        self.assertEqual(events[9:], [(job, point) for job in (PAVING, RAIL) for point in (NEAR_ROAD, *FAR_ROADS)])
        self.assertEqual(game.world.tile_at(*SPUR).overlays, Overlay.ROAD)
        self.assertEqual(game.world.tile_at(*OUTSIDE).overlays, Overlay(0))
        self.assertEqual((worker.x, worker.y), CAPITAL)
        self.assertTrue(worker.fortified)
        self.assertFalse(worker.automating)
        self.assertNotIn(worker.id, controls.controller.ai.plans)

    def test_road_and_irrigation_are_one_project_across_a_save(self):
        game, worker, controls = corridor_fixture()
        surface_at(game, (NEAR_ROAD, *FAR_ROADS), Overlay.ROAD)
        worker.x, worker.y = STRONG_FARM
        self.assertEqual(controls.toggle_worker_automation(), 'Worker automated')
        self.assertEqual(worker.worker_job, ROAD)
        loaded = loads(dumps(controls.controller))
        game = loaded.game
        worker = game.units[0]
        controls = HumanUnits(loaded, selected=worker.id)
        for _ in range(3):
            advance_worker(game, worker)

        # A newer city connection has priority over new irrigation projects.
        # The road already started as a pair still gets its own irrigation first.
        surface_at(game, (NEAR_ROAD,), Overlay(0))
        begin_unit_turn(game, worker)
        controls.continue_automated_work(worker)
        self.assertEqual((worker.x, worker.y, worker.worker_job), (*STRONG_FARM, IRRIGATION))
        self.assertIsNone(loaded.ai.plans[worker.id].followup)

    def test_incomplete_road_pair_is_cancelled_if_the_city_loses_its_plot(self):
        game, worker, controls = corridor_fixture()
        surface_at(game, (NEAR_ROAD, *FAR_ROADS), Overlay.ROAD)
        worker.x, worker.y = STRONG_FARM
        controls.toggle_worker_automation()
        self.assertEqual(worker.worker_job, ROAD)
        advance_worker(game, worker)
        self.assertGreater(worker.worker_progress, 0)
        game.ownership.pop(STRONG_FARM)

        begin_unit_turn(game, worker)
        controls.continue_automated_work(worker)
        self.assertEqual(worker.worker_progress, 0)
        self.assertEqual(game.world.tile_at(*STRONG_FARM).overlays, Overlay(0))
        self.assertNotEqual(controls.controller.ai.plans[worker.id].path.destination, STRONG_FARM)

    def test_paired_road_can_connect_materials_required_for_the_followup(self):
        for job, point, supply in ((IRRIGATION, STRONG_FARM, NEAR), (MINING, MINE, CAPITAL)):
            with self.subTest(job=job):
                game, worker, controls = corridor_fixture()
                surface_at(game, (NEAR_ROAD, *FAR_ROADS), Overlay.ROAD)
                if job == MINING:
                    surface_at(game, (STRONG_FARM, WEAK_FARM), Overlay.IRRIGATION)
                else:
                    surface_at(game, (WEAK_FARM, MINE), Overlay.MINE)
                rules = game.scenario.rules
                jobs = tuple(replace(definition, required_resources=(0,)) if index == job else definition
                             for index, definition in enumerate(rules.worker_jobs[:3]))
                game.scenario.rules = replace(rules, worker_jobs=jobs,
                                              resources=(replace(rules.resources[0], prerequisite=-1),))
                worker.x, worker.y = point
                plan, home = plan_automated_work(game, worker, set(), None)
                self.assertIsNone(plan)
                self.assertTrue(home.reachable)

                game.world = replace(game.world, tiles=tuple(
                    replace(tile, resource=0) if (tile.x, tile.y) == supply else tile for tile in game.world.tiles))
                game.scenario.world = game.world
                self.assertFalse(can_work(game, worker, job))
                controls.toggle_worker_automation()
                self.assertEqual(worker.worker_job, ROAD)
                self.assertEqual(controls.controller.ai.plans[worker.id].followup, job)
                self.assertEqual(game.world.tile_at(*point).overlays, Overlay(0))
                for _ in range(3):
                    advance_worker(game, worker)
                    begin_unit_turn(game, worker)
                    controls.continue_automated_work(worker)
                self.assertTrue(game.world.tile_at(*point).overlays & Overlay.ROAD)
                self.assertEqual((worker.x, worker.y, worker.worker_job), (*point, job))

    def test_other_workers_wait_for_the_first_connection_instead_of_starting_lower_priorities(self):
        game, worker, controls = corridor_fixture()
        other = replace(worker, id=game.allocate_unit_id())
        game.units.append(other)
        controls.toggle_worker_automation()
        controls.selected = other.id
        self.assertEqual(controls.toggle_worker_automation(), 'Worker automated')
        self.assertEqual((other.x, other.y), OUTSIDE)
        self.assertIsNone(other.worker_job)
        self.assertNotIn(other.id, controls.controller.ai.plans)

        surface_at(game, (NEAR_ROAD,), Overlay.ROAD)
        plan, _ = plan_automated_work(game, other, {FAR_ROADS[0]}, None)
        self.assertEqual(plan.path.destination, FAR_ROADS[1])

    def test_counts_existing_foreign_roads_only_with_passage_and_never_works_foreign_plots(self):
        game, worker, _ = corridor_fixture()
        foreign = replace(game.cities[-1], id=game.allocate_city_id(), owner=1, x=10, y=18)
        game.cities.append(foreign)
        game.ownership[NEAR_ROAD] = foreign.id
        bypass = ((7, 9), (9, 9))
        game.world = replace(game.world, tiles=tuple(
            replace(tile, overlays=Overlay.ROAD) if (tile.x, tile.y) == NEAR_ROAD else
            replace(tile, base_terrain=0, overlay_terrain=0) if (tile.x, tile.y) in bypass else tile
            for tile in game.world.tiles))
        plan, _ = plan_automated_work(game, worker, set(), None)
        self.assertEqual(plan.path.destination, bypass[0])
        self.assertEqual(plan.job, ROAD)
        game.diplomacy.relationships[worker.owner, foreign.owner] = Relationship(right_of_passage=True)
        plan, _ = plan_automated_work(game, worker, set(), None)
        self.assertEqual(plan.path.destination, FAR_ROADS[0])
        self.assertEqual(plan.job, ROAD)
