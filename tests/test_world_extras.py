from dataclasses import replace
import unittest

from strategy.grid import distance, rank_distance
from openciv3.rules import ResourceKind
from openciv3.world import Overlay
from openciv3.world_extras import add_barbarian_camps, add_bonus_grassland
from test_world_resources import resource_rules, resource_world


class WorldExtraTests(unittest.TestCase):
    def test_bonus_grassland_keeps_other_flags_and_excludes_resources_and_hills(self):
        world=resource_world(42,4)
        world=replace(world,tiles=tuple(replace(t,bonuses=32,resource=0 if i%5==0 else -1) for i,t in enumerate(world.tiles)))
        result=add_bonus_grassland(world)
        self.assertEqual(result,add_bonus_grassland(world))
        self.assertTrue(any(t.bonus_grassland for t in result.tiles))
        self.assertTrue(any(t.bonus_grassland and t.overlay_terrain==7 for t in result.tiles))
        for before,after in zip(world.tiles,result.tiles):
            self.assertEqual(after.bonuses & 32,32)
            if before.resource>=0 or before.base_terrain!=2 or before.overlay_terrain in (5,6,10):
                self.assertEqual(before,after)
        self.assertTrue(all(not t.bonus_grassland for t in world.tiles))

    def test_activity_counts_rounding_spacing_and_start_exclusion(self):
        resources,_=resource_rules()
        world=resource_world(42,4)
        starts=((20,20),(60,40))
        for activity,expected in ((-1,0),(0,19),(1,19),(2,24),(3,28)):
            result=add_barbarian_camps(world,resources,activity,starts)
            camps=[t for t in result.tiles if t.overlays & Overlay.BARBARIAN_CAMP]
            # 1920 land tiles -> baseline 19; midpoint 28.5 rounds to even 28.
            self.assertEqual(len(camps),expected)
            for i,tile in enumerate(camps):
                self.assertNotIn(tile.overlay_terrain,(6,10,11,12,13))
                self.assertTrue(all(distance(result,tile,result.tile_at(*p))>=6 for p in starts))
                self.assertTrue(all(rank_distance(result,tile,n)>2 for n in camps[i+1:]))
        self.assertEqual(add_barbarian_camps(world,resources,3,starts),add_barbarian_camps(world,resources,3,starts))

    def test_rare_resources_and_tiny_components_excluded(self):
        resources,_=resource_rules()
        world=resource_world(0,4)
        world=replace(world,tiles=tuple(replace(t,resource=0 if i%2 else 2) for i,t in enumerate(world.tiles)))
        self.assertTrue(all(resources[t.resource].kind!=ResourceKind.BONUS for t in world.tiles))
        self.assertEqual(add_barbarian_camps(world,resources,3,()),world)
        tiny=replace(world,tiles=tuple(replace(t,resource=-1,continent=i) for i,t in enumerate(world.tiles)))
        self.assertEqual(add_barbarian_camps(tiny,resources,3,()),tiny)
        with self.assertRaises(ValueError): add_barbarian_camps(world,resources,99,())
        with self.assertRaises(ValueError): add_barbarian_camps(world,resources,1,((0,1),))
