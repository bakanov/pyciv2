from dataclasses import replace
import hashlib
import itertools
import json
from pathlib import Path
import struct
import unittest

from strategy.random import MapRandom
from openciv3.world_textures import assign_textures, texture_for_junction
from openciv3.world_biomes import Temperature, add_biomes
from openciv3.world_elevation import WorldAge, add_elevation
from openciv3.world_shape import Landform, generate_shape
from openciv3.world_size import WorldSize
from openciv3.world_vegetation import Climate
from test_world_elevation import reference_world


class WorldTextureTests(unittest.TestCase):
    def test_all_junctions_match_original_assignment(self):
        rows=json.loads((Path(__file__).parent/'fixtures/legacy_textures.json').read_text())
        for row in rows:
            random=MapRandom(row['seed'])
            data=bytearray()
            errors=0
            for junction in itertools.product((0,1,2,3,4,11,12,13),repeat=4):
                try:
                    sheet,index=texture_for_junction(junction,random)
                    self.assertIn(sheet,(0,1,2,3,4,6,7,8))
                    self.assertTrue(0<=index<81)
                except ValueError:
                    sheet=index=-1
                    errors+=1
                data.extend(struct.pack('<ii',sheet,index))
            self.assertEqual(errors,row['errors'])
            self.assertEqual(hashlib.sha256(data).hexdigest(),row['sha'])

    def test_position_weights_and_flood_plains(self):
        self.assertEqual(texture_for_junction((2,11,3,11),MapRandom(0)),(0,61))
        for junction in ((4,2,11,4),(4,4,4,4),(1,4,2,11)):
            self.assertEqual(texture_for_junction(junction,MapRandom(0)),
                             texture_for_junction(tuple(0 if t==4 else t for t in junction),MapRandom(0)))
        with self.assertRaises(ValueError): texture_for_junction((5,2,2,2),MapRandom(0))

    def test_map_edges_and_water_variants_preserve_tile_data(self):
        world=reference_world(42)
        world=replace(world,tiles=tuple(replace(t,base_terrain=13,overlay_terrain=13) for t in world.tiles))
        result=assign_textures(world)
        self.assertEqual(result,assign_textures(world))
        self.assertEqual(result.tiles[0].texture_file,6)  # off-map neighbors render as coast
        interior=[t for t in result.tiles if t.y>=2]
        self.assertTrue(all(t.texture_file==8 for t in interior))
        self.assertGreater(len({t.texture_index for t in interior}),50)
        self.assertTrue(all(replace(after,texture_file=before.texture_file,texture_index=before.texture_index)==before
                            for before,after in zip(world.tiles,result.tiles)))
        self.assertTrue(all(t.texture_file==-1 for t in world.tiles))

    def test_generated_landforms_have_valid_texture_assignments(self):
        size=WorldSize(16,100,'Texture test',40,4,4,40)
        for form in Landform:
            world=generate_shape(size,42,form,70,max_attempts=1).world
            world=add_biomes(add_elevation(world,WorldAge.FOUR_BILLION),Temperature.COOL,Climate.NORMAL)
            textured=assign_textures(world)
            self.assertTrue(all(0<=t.texture_file<=8 and 0<=t.texture_index<=80 for t in textured.tiles))
            self.assertTrue(any(t.texture_file<6 for t in textured.tiles))
