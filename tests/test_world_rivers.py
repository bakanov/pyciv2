from dataclasses import replace
import hashlib
import json
from pathlib import Path
import unittest

from openciv3.hydrology import Hydrology, river_edges
from openciv3.world_rivers import add_flood_plains, add_rivers
from test_world_elevation import reference_world


def river_world(seed, wrap_y=True):
    world = reference_world(seed)
    tiles = []
    for tile in world.tiles:
        x, y = tile.x, tile.y
        terrain = 13 if x < 8 or x > 72 else 0 if (x+3*y)%9 == 0 else 2
        overlay = 13 if terrain == 13 else 5 if (x+5*y)%17 == 0 else terrain
        tiles.append(replace(tile, base_terrain=terrain, overlay_terrain=overlay))
    return replace(world, wrap_y=wrap_y, tiles=tuple(tiles))


class WorldRiverTests(unittest.TestCase):
    def test_rivers_and_flood_plains_match_legacy_methods(self):
        rows = json.loads((Path(__file__).parent/'fixtures/legacy_rivers.json').read_text())
        for row in rows:
            with self.subTest(seed=row['seed'], ocean=row['ocean']):
                original = river_world(row['seed'])
                result = add_flood_plains(add_rivers(original, row['ocean']))
                data = bytes(v for t in result.tiles for v in (t.river_connections, t.base_terrain, t.overlay_terrain))
                self.assertEqual(hashlib.sha256(data).hexdigest(), row['sha'])
                self.assertEqual(sum(bool(t.river_connections) for t in result.tiles), row['river_tiles'])
                self.assertEqual(sum(t.base_terrain == 4 for t in result.tiles), row['flood_plains'])
                self.assertTrue(all(t.river_connections == 0 for t in original.tiles))
                self.check_edges(result)

    def check_edges(self, world):
        for tile in world.tiles:
            self.assertEqual(tile.river_connections, river_edges(world, tile))
            for direction, (dx, dy) in ((1, (1,-1)), (3,(1,1)), (5,(-1,1)), (7,(-1,-1))):
                neighbor = world.tile_at(tile.x+dx, tile.y+dy)
                if neighbor is not None:
                    self.assertEqual(bool(tile.river_connections & (1 << direction)),
                                     bool(neighbor.river_connections & (1 << ((direction+4)%8))))

    def test_unwrapped_edges_repeat_and_have_reciprocal_crossings(self):
        world = replace(river_world(42, False), wrap_x=False)
        first = add_rivers(world, 60)
        self.assertEqual(first, add_rivers(world, 60))
        self.assertTrue(any(t.river_connections for t in first.tiles))
        self.check_edges(first)
        hydro = Hydrology.from_world(first)
        self.assertTrue(all(hydro.fresh_access(first, t) for t in first.tiles if t.river_connections))

    def test_no_sources_and_zero_cap_leave_rivers_empty(self):
        world = reference_world(0)
        self.assertEqual(add_rivers(world, 70), world)
        tiles = tuple(replace(t, base_terrain=2, overlay_terrain=5) for t in world.tiles[:80])
        small = replace(world, height=2, tiles=tiles)
        self.assertEqual(add_rivers(small, 80), small)
        with self.assertRaises(ValueError):
            add_rivers(world, 50)

    def test_only_flat_riverside_desert_becomes_flood_plain(self):
        world = reference_world(0)
        tiles = list(world.tiles)
        for index, (base, overlay, flags) in enumerate(((0,0,2),(0,5,2),(0,7,2),(0,0,0),(2,2,2),(13,13,2))):
            tiles[index] = replace(tiles[index], base_terrain=base, overlay_terrain=overlay, river_connections=flags)
        world = replace(world, tiles=tuple(tiles))
        result = add_flood_plains(world)
        self.assertEqual((result.tiles[0].base_terrain,result.tiles[0].overlay_terrain), (4,4))
        self.assertEqual(result.tiles[1:], world.tiles[1:])
        self.assertEqual(result.tiles[0].river_connections, 2)
