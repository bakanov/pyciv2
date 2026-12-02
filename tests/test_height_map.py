import hashlib
import json
from pathlib import Path
import unittest

from strategy.height_map import HeightMap, NOISE_WIDTH, NOISE_HEIGHT
from strategy.noise import OpenSimplexNoise


class HeightMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reference = json.loads((Path(__file__).parent/'fixtures/legacy_noise.json').read_text())

    def test_noise_matches_legacy_for_all_dimensions_and_signed_seeds(self):
        generators = {row['seed']:OpenSimplexNoise(row['seed']) for row in self.reference['samples']}
        for row in self.reference['samples']:
            with self.subTest(seed=row['seed'],point=row['point']):
                self.assertAlmostEqual(generators[row['seed']].evaluate(row['point']),row['value'],delta=1e-14)

    def test_full_height_fields_and_sea_levels_match_legacy(self):
        for row in self.reference['heights']:
            with self.subTest(case=row):
                height = HeightMap(row['seed'],row['width'],row['height'],row['scale'],
                                   wrap_x=row['wx'],wrap_y=row['wy'],force_low_poles=row['force'])
                pixels = bytes(height.get_height(x,y) for x in range(height.width) for y in range(height.height))
                self.assertEqual(hashlib.sha256(pixels).hexdigest(),row['sha'])
                self.assertEqual([height.find_sea_level(p) for p in (0,60,70,80,100)],row['sea'])

    def test_wrapped_samples_are_periodic_and_polar_constraint_is_optional(self):
        noise = OpenSimplexNoise(41)
        for wx,wy in ((True,False),(False,True),(True,True)):
            point = HeightMap.sample(noise,17,23,.05,wx,wy,False)
            if wx:
                self.assertAlmostEqual(point,HeightMap.sample(noise,17+NOISE_WIDTH,23,.05,wx,wy,False),places=11)
            if wy:
                self.assertAlmostEqual(point,HeightMap.sample(noise,17,23+NOISE_HEIGHT,.05,wx,wy,False),places=11)
        self.assertEqual(HeightMap.sample(noise,7,0,.05,True,False,True),0)
        self.assertEqual(HeightMap.sample(noise,7,NOISE_HEIGHT-1,.05,True,False,True),0)
        self.assertNotEqual(HeightMap.sample(noise,7,0,.05,True,False,False),0)

    def test_invalid_dimensions_scale_coordinates_and_coverage_rejected(self):
        for width,height,scale in ((0,64,.05),(128,1,.05),(128,64,0),(128,64,float('nan'))):
            with self.assertRaises(ValueError): HeightMap(0,width,height,scale)
        height = HeightMap(0,4,4,.05)
        for x,y in ((-1,0),(4,0),(0,4)):
            with self.assertRaises(ValueError): height.get_height(x,y)
        for coverage in (-1,101):
            with self.assertRaises(ValueError): height.find_sea_level(coverage)
        for coordinates in ((1.0,), (1.0,)*5):
            with self.assertRaises(ValueError): OpenSimplexNoise(0).evaluate(list(coordinates))
