from dataclasses import replace
import unittest

from openciv3.rules import FoliageAction, WorkerJob, TechnologyEffect
from openciv3.unit_rules import UnitOrder
from openciv3.worker_rules import can_work, replaced_improvements, worker_speed, worker_job_cost
from openciv3.world import Overlay
import test_pathfinding
import test_city_roads
import test_trade_network


class WorkerRulesTests(unittest.TestCase):
    def fixture(self,order='Build Road'):
        game,unit = test_pathfinding.PathfindingTests().fixture()
        unit.x,unit.y = 12,10
        rules = game.scenario.rules
        foliage = {7: FoliageAction.CLEAR_FOREST, 8: FoliageAction.CLEAR_WETLANDS}
        game.scenario.rules = replace(rules,worker_jobs=(WorkerJob('Job','',6,-1,(),order),),
            terrains=tuple(replace(terrain, worker_job=foliage.get(i, FoliageAction.NONE))
                           for i, terrain in enumerate(rules.terrains)),
            units=(replace(rules.units[0],orders=UnitOrder.BUILD_ROAD|UnitOrder.BUILD_RAILROAD|UnitOrder.BUILD_MINE|
                UnitOrder.IRRIGATE|UnitOrder.CLEAR_FOREST|UnitOrder.CLEAR_JUNGLE|UnitOrder.BUILD_BARRICADE|
                UnitOrder.CLEAR_POLLUTION),))
        return game,unit

    def change(self,game,**fields):
        return test_pathfinding.PathfindingTests().change(game,(12,10),**fields)

    def test_roads_upgrade_and_prerequisites(self):
        game,unit = self.fixture()
        self.assertTrue(can_work(game,unit,0))
        self.change(game,overlays=Overlay.ROAD)
        self.assertFalse(can_work(game,unit,0))
        job = replace(game.scenario.rules.worker_jobs[0],order='Build Railroad',prerequisite=99)
        game.scenario.rules = replace(game.scenario.rules,worker_jobs=(job,))
        self.assertFalse(can_work(game,unit,0))
        game.players[unit.owner].known_technologies.add(99)
        self.assertTrue(can_work(game,unit,0))
        self.change(game,overlays=Overlay.RAILROAD)
        self.assertFalse(can_work(game,unit,0))

    def test_mine_replaces_irrigation_but_requires_positive_bonus(self):
        game,unit = self.fixture('Build Mine')
        tile = self.change(game,overlays=Overlay.IRRIGATION | Overlay.ROAD)
        terrains = tuple(replace(t,mining_bonus=1) for t in game.scenario.rules.terrains)
        game.scenario.rules = replace(game.scenario.rules,terrains=terrains)
        self.assertTrue(can_work(game,unit,0))
        job = game.scenario.rules.worker_jobs[0]
        self.assertEqual(replaced_improvements(tile, job), Overlay.IRRIGATION)
        self.assertEqual(replaced_improvements(tile, replace(job, order='BuildRailroad')), Overlay(0))
        tile = self.change(game, overlays=Overlay.FORTRESS)
        self.assertEqual(replaced_improvements(tile, replace(job, order='BuildBarricade')), Overlay(0))
        self.change(game,overlays=Overlay.MINE)
        self.assertFalse(can_work(game,unit,0))

    def test_irrigation_chain_and_city_restriction(self):
        game,unit = self.fixture('Irrigate')
        game.scenario.rules = replace(game.scenario.rules,
            terrains=tuple(replace(t,irrigation_bonus=1) for t in game.scenario.rules.terrains))
        self.assertFalse(can_work(game,unit,0))
        test_pathfinding.PathfindingTests().change(game,(14,10),overlays=Overlay.IRRIGATION)
        self.assertTrue(can_work(game,unit,0))
        unit.x,unit.y = 10,10
        self.assertFalse(can_work(game,unit,0))

    def test_clearing_and_job_cost(self):
        game,unit = self.fixture('Clear Forest')
        tile = self.change(game,overlay_terrain=7)
        game.scenario.rules = replace(game.scenario.rules,
            terrains=tuple(replace(t,movement_cost=2) for t in game.scenario.rules.terrains))
        self.assertTrue(can_work(game,unit,0))
        self.assertEqual(worker_job_cost(game,tile,game.scenario.rules.worker_jobs[0]),12)
        terrains = list(game.scenario.rules.terrains)
        terrains[2] = replace(terrains[2], worker_job=FoliageAction.CLEAR_WETLANDS)
        game.scenario.rules = replace(game.scenario.rules, terrains=tuple(terrains))
        self.change(game,overlay_terrain=2)
        self.assertFalse(can_work(game,unit,0))
        game.scenario.rules = replace(game.scenario.rules,
            worker_jobs=(replace(game.scenario.rules.worker_jobs[0],order='Clear Jungle'),))
        self.assertTrue(can_work(game,unit,0))

    def test_legacy_clear_pollution_order(self):
        game, unit = self.fixture('Clear Pollution')
        self.assertFalse(can_work(game, unit, 0))
        self.change(game, overlays=Overlay.POLLUTION)
        self.assertTrue(can_work(game, unit, 0))

    def test_work_rate_captive_trait_government_and_technology(self):
        game,unit = self.fixture()
        player = game.players[unit.owner]
        civs = list(game.scenario.civilizations)
        civs[unit.owner] = replace(civs[unit.owner],traits=('Industrious',))
        game.scenario.civilizations = tuple(civs)
        governments = tuple(replace(g,worker_rate=4) for g in game.scenario.rules.governments)
        technology = replace(game.scenario.rules.technologies[0],effects=TechnologyEffect.DOUBLE_WORKER_RATE)
        game.scenario.rules = replace(game.scenario.rules,governments=governments,technologies=(technology,))
        player.known_technologies = {0}
        self.assertEqual(worker_speed(game,unit),12)
        unit.nationality = 1
        self.assertEqual(worker_speed(game,unit),6)
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, units=(replace(rules.units[0], worker_strength=1.5),))
        self.assertEqual(worker_speed(game, unit), 9)
        unit.nationality = unit.owner
        self.assertEqual(worker_speed(game, unit), 18)

    def test_turn_estimate_with_government_and_worker_technology(self) -> None:
        from openciv3.worker_jobs import turns_to_finish

        game, unit = self.fixture()
        player = game.players[unit.owner]
        unit.nationality = unit.owner
        rules = game.scenario.rules
        technology = replace(rules.technologies[0], effects=TechnologyEffect.DOUBLE_WORKER_RATE)
        for rate, researched, expected in ((1, False, 12), (2, False, 6),
                                           (3, False, 4), (4, False, 3), (3, True, 2)):
            with self.subTest(rate=rate, researched=researched):
                game.scenario.rules = replace(
                    rules,
                    worker_jobs=(replace(rules.worker_jobs[0], turns_to_complete=12),),
                    technologies=(technology,),
                    governments=tuple(replace(g, worker_rate=rate) for g in rules.governments),
                )
                player.known_technologies = {0} if researched else set()
                self.assertEqual(turns_to_finish(game, unit, 0), expected)

    def test_real_biq_order_spacing_connects_city_road(self):
        helper = test_city_roads.CityRoadTests()
        game = helper.fixture()
        game.scenario.rules = replace(game.scenario.rules,worker_jobs=(
            replace(game.scenario.rules.worker_jobs[0],order='Build Road'),))
        test_trade_network.TradeNetworkTests().tile(game,(12,10),overlays=Overlay.ROAD)
        self.assertEqual(helper.connect(game),Overlay.ROAD)
