from dataclasses import replace
import hashlib
import json
from pathlib import Path
import struct
import unittest

from openciv3.binary import Record
from strategy.grid import within_rank
from openciv3.hydrology import is_water
from openciv3.rules import Resource, ResourceKind, Terrain, Yield
from openciv3.world_resources import add_resources
from test_rules import terrain
from test_world_elevation import reference_world

ALLOWED = ((), (0,2,4), (0,2,4), (), (), (), (2,), (0,1), (), (), (), (3,5), (), ())


def resource_rules():
    resources = tuple(Resource(f'r{i}', '', ResourceKind(kind), ratio, 0, i, -1, Yield(0,0,0))
                      for i, (kind, ratio) in enumerate(zip((1,1,2,2,0,0,0), (0,100,150,0,0,0,0))))
    base = Terrain.from_record(Record(memoryview(terrain()), 'TERR'))
    terrains = tuple(replace(base, possible_resources=allowed) for allowed in ALLOWED)
    return resources, terrains


def resource_world(seed, civs):
    world = reference_world(seed)
    tiles = []
    for tile in world.tiles:
        x,y = tile.x,tile.y
        continent = 0 if x<32 else 1 if x<48 else 2
        base = (2,11,1)[continent]
        overlay = 11 if continent == 1 else 7 if (x+3*y)%7 == 0 else 6 if (x+5*y)%11 == 0 else base
        tiles.append(replace(tile, continent=continent, base_terrain=base, overlay_terrain=overlay))
    return replace(world, wrap_y=True, civilization_count=civs, tiles=tuple(tiles))


class WorldResourceTests(unittest.TestCase):
    def test_matches_original_placement_for_both_seeds_and_civilization_counts(self):
        resources, terrains = resource_rules()
        rows = json.loads((Path(__file__).parent/'fixtures/legacy_resources.json').read_text())
        for row in rows:
            with self.subTest(seed=row['seed'], civs=row['civs']):
                world = resource_world(row['seed'], row['civs'])
                result = add_resources(world, resources, terrains)
                ids = [t.resource for t in result.tiles]
                self.assertEqual(hashlib.sha256(struct.pack('<'+'i'*len(ids),*ids)).hexdigest(),row['sha'])
                self.assertEqual([ids.count(r) for r in range(7)], row['counts'])
                self.assertTrue(all(t.resource == -1 for t in world.tiles))
                for tile in result.tiles:
                    if tile.resource >= 0:
                        self.assertIn(tile.resource, terrains[tile.overlay_terrain].possible_resources)
                        if is_water(tile):
                            self.assertTrue(any(not is_water(n) for n in within_rank(result,tile,2)))
                for luxury in (0,1):
                    self.assertLessEqual(len({t.continent for t in result.tiles if t.resource == luxury}),1)

    def test_bonus_resources_do_not_overwrite_or_touch_existing_resources(self):
        resources, terrains = resource_rules()
        resources = tuple(replace(r, kind=ResourceKind.BONUS) for r in resources)
        world = resource_world(42,4)
        tiles = list(world.tiles)
        tiles[10] = replace(tiles[10], resource=0)
        world = replace(world, tiles=tuple(tiles))
        result = add_resources(world,resources,terrains)
        self.assertEqual(result.tiles[10].resource,0)
        self.assertTrue(any(t.resource == 5 for t in result.tiles))
        for tile in result.tiles:
            if tile.resource >= 0:
                self.assertTrue(all(n.resource == -1 for n in result.neighbors(tile)))

    def test_rare_resources_skip_small_components_and_permissions_are_required(self):
        resources, terrains = resource_rules()
        world = resource_world(0,4)
        # Give every tile its own component: rare resources must be excluded.
        world = replace(world, tiles=tuple(replace(t,continent=i) for i,t in enumerate(world.tiles)))
        result = add_resources(world,resources,terrains)
        self.assertTrue(all(t.resource < 0 or resources[t.resource].kind == ResourceKind.BONUS for t in result.tiles))
        forbidden = tuple(replace(t,possible_resources=()) for t in terrains)
        self.assertEqual(add_resources(world,resources,forbidden),world)

    def test_invalid_inputs_are_rejected(self):
        resources, terrains = resource_rules()
        world = resource_world(0,4)
        for bad in (replace(world,civilization_count=-1),
                    replace(world,tiles=(replace(world.tiles[0],continent=-1),)+world.tiles[1:]),
                    replace(world,tiles=(replace(world.tiles[0],resource=99),)+world.tiles[1:])):
            with self.assertRaises(ValueError): add_resources(bad,resources,terrains)
        with self.assertRaises(ValueError): add_resources(world,resources,terrains,workable_rank=-1)
        with self.assertRaises(ValueError): add_resources(world,(replace(resources[0],appearance_ratio=-1),)+resources[1:],terrains)
