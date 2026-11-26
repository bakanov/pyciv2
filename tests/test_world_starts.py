from dataclasses import replace
import unittest

from strategy.grid import distance
from openciv3.rules import Yield
from openciv3.world import Overlay
from openciv3.world_starts import choose_starts, score_locations
from test_world_resources import resource_rules, resource_world


class WorldStartTests(unittest.TestCase):
    def fixture(self):
        resources, terrains = resource_rules()
        terrains = tuple(replace(t, allow_cities=i in (0,1,2,3,4,5)) for i,t in enumerate(terrains))
        world = resource_world(42,4)
        return world,resources,terrains

    def test_scoring_weights_immediate_tiles_twice_and_rivers_and_coasts(self):
        world,resources,terrains = self.fixture()
        world = replace(world, tiles=tuple(replace(t,base_terrain=2,overlay_terrain=2,continent=0) for t in world.tiles))
        zero = score_locations(world,terrains,lambda t: Yield(0,0,0))
        food = score_locations(world,terrains,lambda t: Yield(1,0,0))
        shield = score_locations(world,terrains,lambda t: Yield(0,1,0))
        commerce = score_locations(world,terrains,lambda t: Yield(0,0,1))
        point = (20,20)
        self.assertEqual(food[point]-zero[point],600)  # 9 immediate + 21 workable tiles
        self.assertEqual(shield[point]-zero[point],360)
        self.assertEqual(commerce[point]-zero[point],120)
        tiles=list(world.tiles)
        index=20*40+10
        tiles[index]=replace(tiles[index],river_connections=2)
        river=replace(world,tiles=tuple(tiles))
        self.assertEqual(score_locations(river,terrains,lambda t: Yield(0,0,0))[point]-zero[point],35)
        tiles[index]=replace(tiles[index],river_connections=0)
        tiles[index+1]=replace(tiles[index+1],base_terrain=11,overlay_terrain=11)
        coastal=replace(world,tiles=tuple(tiles))
        self.assertEqual(score_locations(coastal,terrains,lambda t: Yield(0,0,0))[point]-zero[point],30)

    def test_starts_relax_missing_luxuries_and_preserve_spacing(self):
        world,resources,terrains = self.fixture()
        result=choose_starts(world,resources,terrains,lambda t: Yield(2,1,0))
        self.assertTrue(result.complete)
        self.assertEqual(len(set(result.points)),4)
        self.assertEqual(result,choose_starts(world,resources,terrains,lambda t: Yield(2,1,0)))
        for i,point in enumerate(result.points):
            tile=world.tile_at(*point)
            self.assertTrue(terrains[tile.overlay_terrain].allow_cities)
            for other in result.points[i+1:]:
                neighbor=world.tile_at(*other)
                if tile.continent==neighbor.continent:
                    self.assertGreaterEqual(distance(world,tile,neighbor),world.civilization_distance)

    def test_small_island_fallback_and_shortfall_are_explicit(self):
        world,resources,terrains=self.fixture()
        # Only one tile allows cities; repeated fallback passes must not duplicate it.
        tiles=tuple(replace(t,base_terrain=11,overlay_terrain=11,continent=1) for t in world.tiles)
        tiles=(replace(tiles[0],base_terrain=2,overlay_terrain=2,continent=0),)+tiles[1:]
        world=replace(world,tiles=tiles,civilization_distance=0)
        result=choose_starts(world,resources,terrains,lambda t: Yield(2,0,0))
        self.assertEqual(result.points,((0,0),))
        self.assertFalse(result.complete)
        self.assertEqual(result.requested,4)
        empty=choose_starts(replace(world,civilization_count=0),resources,terrains,lambda t: Yield(2,0,0))
        self.assertTrue(empty.complete)
        self.assertEqual(empty.points,())

    def test_camps_and_invalid_settings(self):
        world,resources,terrains=self.fixture()
        tile=world.tiles[1]
        tiles=list(world.tiles)
        tiles[1]=replace(tile,overlays=Overlay.BARBARIAN_CAMP)
        result=score_locations(replace(world,tiles=tuple(tiles)),terrains,lambda t: Yield(2,0,0))
        self.assertNotIn((tile.x,tile.y),result)
        with self.assertRaises(ValueError): choose_starts(replace(world,civilization_count=-1),resources,terrains,lambda t: Yield(0,0,0))
        with self.assertRaises(ValueError): score_locations(world,terrains,lambda t: Yield(0,0,0),workable_rank=0)
