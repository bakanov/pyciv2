from dataclasses import replace
import os
from pathlib import Path
import unittest

from strategy.grid import distance
from openciv3.json_rules import decode_rule_catalog, records
from openciv3.rules import RuleCatalog
from openciv3.scenario import Scenario
from openciv3.standalone import load_ruleset
from openciv3.world import Overlay, OwnerKind
from openciv3.world_generation import WorldSettings, generate_world
from openciv3.world_shape import Landform
from openciv3.world_vegetation import FOREST, JUNGLE, MARSH
from openciv3.world_size import WorldSize
from openciv3.yields import tile_yield
import test_yields


class WorldSettingsTests(unittest.TestCase):
    def test_invalid_settings_fail_before_generating(self):
        settings=WorldSettings(WorldSize(16,100,'Test',60,8,4,80),42)
        _,_,_,rules=test_yields.YieldTests().fixture()
        for bad in (replace(settings,ocean_percent=90),replace(settings,barbarian_activity=10),
                    replace(settings,workable_rank=0),replace(settings,max_shape_attempts=0),
                    replace(settings,size=replace(settings.size,civilization_count=0)),
                    replace(settings,landform='unknown')):
            with self.assertRaises(ValueError): generate_world(bad,rules)
        with self.assertRaises(ValueError): generate_world(settings,replace(rules,terrains=()))

    def test_json_rules_can_disable_vegetation_in_generated_worlds(self):
        root = load_ruleset(Path(__file__).resolve().parents[1] / 'C7')
        settings = WorldSettings(WorldSize(16, 100, 'Test', 60, 8, 4, 80), 42,
                                 landform=Landform.CONTINENTS, max_shape_attempts=1)
        overlay_types = (FOREST, JUNGLE, MARSH)
        regular = generate_world(settings, decode_rule_catalog(root)).world
        self.assertTrue(any(tile.overlay_terrain in overlay_types for tile in regular.tiles))
        for row in records(root, 'terrainTypes'):
            if row['key'] in ('forest', 'jungle', 'marsh'):
                row['allowedInTerrain'] = []
        empty = generate_world(settings, decode_rule_catalog(root)).world
        self.assertFalse(any(tile.overlay_terrain in overlay_types for tile in empty.tiles))

    def test_neutral_yields_match_traitless_civilization(self):
        tile,player,civilization,rules=test_yields.YieldTests().fixture()
        neutral=replace(civilization,traits=())
        for terrain in (0,2,11):
            for overlay in (Overlay(0),Overlay.IRRIGATION,Overlay.MINE):
                current=replace(tile,base_terrain=terrain,overlay_terrain=terrain,overlays=overlay)
                self.assertEqual(tile_yield(current,player,None,rules),tile_yield(current,player,neutral,rules))


@unittest.skipUnless(os.environ.get('OPENCIV3_TEST_MEDIA'),'Requires Conquests rules')
class WorldGenerationIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scenario=Scenario.load(Path(os.environ['OPENCIV3_TEST_MEDIA'])/'Conquests/conquests.biq')
        cls.rules=RuleCatalog.from_scenarios(scenario,scenario)
        cls.settings=WorldSettings(WorldSize(16,100,'Test',60,8,4,80),42,
                                   landform=Landform.CONTINENTS,max_shape_attempts=1)
        cls.generated=generate_world(cls.settings,cls.rules)

    def test_complete_pipeline_with_real_rules_is_repeatable(self):
        result=self.generated
        self.assertEqual(result,generate_world(self.settings,self.rules))
        self.assertTrue(result.complete)
        world=result.world
        self.assertEqual(len(world.tiles),2400)
        self.assertEqual(len(world.starts),4)
        self.assertEqual(len({(s.x,s.y) for s in world.starts}),4)
        self.assertTrue(all(s.owner_kind==OwnerKind.NONE for s in world.starts))
        self.assertTrue(all(0<=t.texture_file<=8 and 0<=t.texture_index<81 for t in world.tiles))
        self.assertTrue(any(t.resource>=0 for t in world.tiles))
        self.assertTrue(any(t.bonus_grassland for t in world.tiles))
        self.assertTrue(any(t.river_connections for t in world.tiles))
        self.assertTrue(any(t.overlays & Overlay.BARBARIAN_CAMP for t in world.tiles))
        for start in world.starts:
            tile=world.tile_at(start.x,start.y)
            self.assertTrue(self.rules.terrains[tile.overlay_terrain].allow_cities)
            self.assertTrue(all(distance(world,tile,camp)>=6 for camp in world.tiles
                                if camp.overlays & Overlay.BARBARIAN_CAMP))
        self.assertFalse(world.units)
        self.assertFalse(world.cities)

    def test_missing_starts_are_reported_and_barbarians_can_be_disabled(self):
        rules=replace(self.rules,terrains=tuple(replace(t,allow_cities=False) for t in self.rules.terrains))
        settings=replace(self.settings,size=replace(self.settings.size,width=40,height=40),barbarian_activity=-1)
        result=generate_world(settings,rules)
        self.assertFalse(result.complete)
        self.assertEqual(result.requested_starts,4)
        self.assertFalse(result.world.starts)
        self.assertFalse(any(t.overlays & Overlay.BARBARIAN_CAMP for t in result.world.tiles))
