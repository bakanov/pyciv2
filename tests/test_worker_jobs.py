from dataclasses import replace
import unittest

from openciv3.worker_jobs import assign_worker_job, advance_worker, turns_to_finish
from openciv3.unit_turns import begin_unit_turn
from openciv3.unit_movement import move_unit
from openciv3.unit_rules import UnitOrder
from openciv3.rules import FoliageAction, WorkerEffect
from openciv3.worker_rules import can_work
from openciv3.world import Overlay
import test_worker_rules
import test_pathfinding


class WorkerJobTests(unittest.TestCase):
    def fixture(self,order='Build Road',cost=6):
        game,unit = test_worker_rules.WorkerRulesTests().fixture(order)
        rules = game.scenario.rules
        game.scenario.rules = replace(rules,
            worker_jobs=(replace(rules.worker_jobs[0],turns_to_complete=cost),),
            governments=tuple(replace(g,worker_rate=2) for g in rules.governments),
            global_rules=(replace(rules.global_rules[0],forest_value_in_shields=5),))
        game.players[unit.owner].known_technologies.clear()
        civs = list(game.scenario.civilizations)
        civs[unit.owner] = replace(civs[unit.owner],traits=())
        game.scenario.civilizations = tuple(civs)
        return game,unit

    def test_cooperative_progress_completes_road_and_resets_workers(self):
        game,unit = self.fixture()
        other = replace(unit,id=1)
        game.units.append(other)
        assign_worker_job(game,unit,0)
        assign_worker_job(game,other,0)
        self.assertEqual(turns_to_finish(game,unit,0),2)
        self.assertIsNone(advance_worker(game,unit))
        self.assertIsNone(advance_worker(game,other))
        result = advance_worker(game,unit)
        self.assertEqual(set(result.workers),{unit.id,other.id})
        self.assertTrue(game.world.tile_at(12,10).overlays & Overlay.ROAD)
        self.assertTrue(game.world.tile_at(10,10).overlays & Overlay.ROAD)
        self.assertIsNone(unit.worker_job)
        self.assertIsNone(other.worker_job)
        self.assertEqual(other.worker_progress,0)
        self.assertEqual(game.visibility[unit.owner].known_overlays[(12,10)],Overlay.ROAD)

    def test_assignment_immediate_completion_and_duplicate_advance_noop(self):
        game,unit = self.fixture(cost=2)
        game.unit_sound_cues = []
        result = assign_worker_job(game,unit,0)
        self.assertIsNotNone(result)
        self.assertEqual(unit.movement_remaining,0)
        self.assertIsNone(advance_worker(game,unit))
        (worker, action), = game.unit_sound_cues
        self.assertEqual((worker.id, worker.worker_job, action), (unit.id, 0, 'ROAD'))

    def test_legacy_barricade_orders_upgrade_fortress(self):
        for label in ('Build Barricades', 'Укрепить крепость'):
            with self.subTest(label=label):
                game, unit = self.fixture(label)
                rules = game.scenario.rules
                civilopedia = '' if label == 'Build Barricades' else 'TFRM_Barricades'
                game.scenario.rules = replace(
                    rules, worker_jobs=(replace(rules.worker_jobs[0], civilopedia_entry=civilopedia),),
                    terrains=tuple(replace(terrain, allow_forts=True) for terrain in rules.terrains),
                )
                test_pathfinding.PathfindingTests().change(game, (unit.x, unit.y), overlays=Overlay.FORTRESS)

                turns = turns_to_finish(game, unit, 0)
                self.assertIsNotNone(turns)
                completed = assign_worker_job(game, unit, 0)
                for _ in range(turns):
                    if completed is not None:
                        break
                    completed = advance_worker(game, unit)

                self.assertIsNotNone(completed)
                self.assertEqual(game.world.tile_at(unit.x, unit.y).overlays, Overlay.BARRICADE)
                self.assertIsNone(unit.worker_job)

    def test_moving_cancels_work_and_discards_progress(self):
        game,unit = self.fixture()
        assign_worker_job(game,unit,0)
        advance_worker(game,unit)
        begin_unit_turn(game,unit)
        move_unit(game,unit,game.world.tile_at(14,10))
        self.assertIsNone(unit.worker_job)
        self.assertEqual(unit.worker_progress,0)

    def test_railroad_completion_extends_to_one_adjacent_city_with_a_road(self):
        game, unit = self.fixture('Build Railroad', cost=2)
        second = replace(game.cities[0], id=game.cities[0].id + 1, x=14, y=10)
        game.cities.append(second)
        helper = test_pathfinding.PathfindingTests()
        for point in ((10, 10), (12, 10), (14, 10)):
            helper.change(game, point, overlays=Overlay.ROAD)
        self.assertIsNotNone(assign_worker_job(game, unit, 0))
        self.assertEqual(game.world.tile_at(12, 10).overlays, Overlay.RAILROAD)
        self.assertCountEqual(
            [game.world.tile_at(city.x, city.y).overlays for city in game.cities],
            [Overlay.ROAD, Overlay.RAILROAD],
        )

    def test_configured_railroad_uses_railroad_eligibility_and_completion(self):
        game, unit = self.fixture(cost=2)
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, worker_jobs=(
            replace(rules.worker_jobs[0], improvement=Overlay.RAILROAD),
        ))
        self.assertFalse(can_work(game, unit, 0))
        helper = test_pathfinding.PathfindingTests()
        for point in ((10, 10), (12, 10)):
            helper.change(game, point, overlays=Overlay.ROAD)
        self.assertIsNotNone(assign_worker_job(game, unit, 0))
        for point in ((10, 10), (12, 10)):
            self.assertEqual(game.world.tile_at(*point).overlays, Overlay.RAILROAD)

    def test_installations_require_permission_and_replace_the_previous_installation(self):
        cases = (
            ('Build Airfield', UnitOrder.BUILD_AIRFIELD, 'allow_airfields', Overlay.AIRFIELD, Overlay.OUTPOST),
            ('Build Radar Tower', UnitOrder.BUILD_RADAR_TOWER, 'allow_radar_towers', Overlay.RADAR_TOWER, Overlay.AIRFIELD),
            ('Build Outpost', UnitOrder.BUILD_OUTPOST, 'allow_outposts', Overlay.OUTPOST, Overlay.RADAR_TOWER),
        )
        for name, order, permission, installed, previous in cases:
            with self.subTest(order=name):
                game, unit = self.fixture(name, cost=2)
                rules = game.scenario.rules
                prototype = replace(rules.units[0], orders=order)
                point = (12, 10)
                tile = test_pathfinding.PathfindingTests().change(
                    game, point, overlays=Overlay.ROAD | previous)
                terrains = list(rules.terrains)
                index = tile.overlay_terrain
                terrains[index] = replace(terrains[index], **{permission: False})
                game.scenario.rules = replace(rules, units=(prototype,), terrains=tuple(terrains))
                self.assertFalse(can_work(game, unit, 0))
                terrains[index] = replace(terrains[index], **{permission: True})
                game.scenario.rules = replace(game.scenario.rules, terrains=tuple(terrains))
                preserved = Overlay.ROAD
                if installed == Overlay.AIRFIELD:
                    self.assertFalse(can_work(game, unit, 0))
                    helper = test_pathfinding.PathfindingTests()
                    helper.change(game, point, overlays=Overlay(0), colony=1)
                    self.assertFalse(can_work(game, unit, 0))
                    helper.change(game, point, colony=-1)
                    preserved = Overlay(0)
                self.assertIsNotNone(assign_worker_job(game, unit, 0))
                self.assertEqual(game.world.tile_at(*point).overlays, preserved | installed)
                self.assertNotIn(unit, game.units)
                self.assertFalse(can_work(game, unit, 0))

    def test_plant_forest_preserves_existing_improvements_and_harvest_history(self):
        game, unit = self.fixture('Plant Forest', cost=2)
        rules = game.scenario.rules
        prototype = replace(rules.units[0], orders=UnitOrder.PLANT_FOREST)
        terrains = list(rules.terrains)
        terrains[0] = replace(terrains[0], worker_job=FoliageAction.PLANT_FOREST)
        game.scenario.rules = replace(rules, units=(prototype,), terrains=tuple(terrains))
        point = (12, 10)
        game.cleared_forests.add(point)
        test_pathfinding.PathfindingTests().change(game, point, overlays=Overlay.ROAD)
        self.assertIsNotNone(assign_worker_job(game, unit, 0))
        tile = game.world.tile_at(*point)
        self.assertEqual((tile.base_terrain, tile.overlay_terrain, tile.overlays), (0, 7, Overlay.ROAD))
        self.assertIn(point, game.cleared_forests)
        self.assertFalse(can_work(game, unit, 0))

    def test_clear_damage_preserves_road_and_rejects_clean_tile(self):
        game, unit = self.fixture('Clear Damage', cost=2)
        rules = game.scenario.rules
        prototype = replace(rules.units[0], orders=UnitOrder.CLEAR_POLLUTION)
        game.scenario.rules = replace(rules, units=(prototype,))
        self.assertFalse(can_work(game, unit, 0))
        test_pathfinding.PathfindingTests().change(
            game, (12, 10), overlays=Overlay.ROAD | Overlay.POLLUTION | Overlay.CRATERS)
        self.assertIsNotNone(assign_worker_job(game, unit, 0))
        self.assertEqual(game.world.tile_at(12, 10).overlays, Overlay.ROAD)
        self.assertFalse(can_work(game, unit, 0))

    def test_configured_wetlands_effect_clears_without_harvesting_forest(self):
        game, unit = self.fixture('Clear Forest', cost=2)
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, worker_jobs=(
            replace(rules.worker_jobs[0], effects=(WorkerEffect.CLEAR_WETLANDS,)),
        ))
        point = (12, 10)
        game.ownership[point] = game.cities[0].id
        test_pathfinding.PathfindingTests().change(game, point, overlay_terrain=7)
        result = assign_worker_job(game, unit, 0)
        self.assertIsNotNone(result)
        self.assertEqual(result.shields, 0)
        self.assertEqual(game.world.tile_at(*point).overlay_terrain, 0)
        self.assertNotIn(point, game.cleared_forests)

    def test_explicit_job_uses_configured_effect_without_builtin_order_bit(self):
        game, unit = self.fixture('Clear Forest', cost=2)
        rules = game.scenario.rules
        units = list(rules.units)
        units[unit.prototype] = replace(units[unit.prototype], orders=UnitOrder(0),
                                        worker_jobs=frozenset({0}))
        job = replace(rules.worker_jobs[0], order='HarvestTrees',
                      effects=(WorkerEffect.CLEAR_WETLANDS,))
        game.scenario.rules = replace(rules, units=tuple(units), worker_jobs=(job,))
        point = (12, 10)
        test_pathfinding.PathfindingTests().change(game, point, overlay_terrain=7)

        self.assertTrue(can_work(game, unit, 0))
        self.assertIsNotNone(assign_worker_job(game, unit, 0))
        self.assertEqual(game.world.tile_at(*point).overlay_terrain, 0)

    def test_forest_clearing_awards_shields_only_once(self):
        game,unit = self.fixture('Clear Forest',cost=2)
        game.ownership[(12,10)] = game.cities[0].id
        helper = test_pathfinding.PathfindingTests()
        helper.change(game,(12,10),overlay_terrain=7)
        result = assign_worker_job(game,unit,0)
        self.assertEqual(result.shields,5)
        self.assertEqual(game.cities[0].shields_stored,5)
        self.assertEqual(game.world.tile_at(12,10).overlay_terrain,0)
        helper.change(game,(12,10),overlay_terrain=7)
        result = assign_worker_job(game,unit,0)
        self.assertEqual(result.shields,0)
        self.assertEqual(game.cities[0].shields_stored,5)

    def test_forest_clearing_preserves_shields_when_production_cannot_use_them(self):
        for has_target in (False, True):
            with self.subTest(has_target=has_target):
                game, unit = self.fixture('Clear Forest', cost=2)
                city = game.cities[0]
                if not has_target:
                    city.select_inflow(None)
                city.shields_stored = 200
                game.ownership[(12, 10)] = city.id
                test_pathfinding.PathfindingTests().change(game, (12, 10), overlay_terrain=7)

                result = assign_worker_job(game, unit, 0)

                self.assertEqual(city.shields_stored, 200)
                self.assertEqual((result.shield_city, result.shields), (None, 0))
                self.assertIn((12, 10), game.cleared_forests)

    def test_changed_tile_cancels_stale_job(self):
        game,unit = self.fixture()
        assign_worker_job(game,unit,0)
        test_pathfinding.PathfindingTests().change(game,(12,10),overlays=Overlay.ROAD)
        self.assertIsNone(advance_worker(game,unit))
        self.assertIsNone(unit.worker_job)
