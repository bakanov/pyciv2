from pathlib import Path
import os
import unittest
from openciv3.palace import PalaceState, load_palace, parse_palace


def config():
    return '''; comment
#PVFNAME_A
3 ; count
A\\base.pcx
A\\roof.pcx
A\\garden.pcx
#PVFNAME_B
3
B\\base.pcx
B\\roof.pcx
B\\garden.pcx
#PVRULES_A
000
100
000
#PVRULES_B
000
100
000
#PV_SPRITE_XLOCS
10
20
30
#PV_SPRITE_YLOCS
15
25
35
#PVICONS_A
a.pcx
ah.pcx
ap.pcx
#PVICONS_B
b.pcx
bh.pcx
bp.pcx
'''


class PalaceTests(unittest.TestCase):
    def test_sections_coordinates_paths_and_prerequisites(self):
        cultures = parse_palace(config())
        self.assertEqual([c.name for c in cultures], ['a', 'b'])
        roof = cultures[0].buildings[1]
        self.assertEqual((roof.index, roof.x, roof.y), (1, 20, 25))
        self.assertEqual(roof.texture, 'Art/PalaceView/A/roof.pcx')
        self.assertEqual(roof.prerequisites, frozenset({0}))
        self.assertEqual(cultures[1].hover, 'Art/PalaceView/bh.pcx')
        self.assertEqual(parse_palace(config()), cultures)  # no parser state leaks

    def test_hover_place_culture_switch_and_order(self):
        state = PalaceState(parse_palace(config()))
        self.assertEqual([b.index for b in state.available()], [0, 2])
        size = lambda path: (5, 5)
        self.assertIsNone(state.hover(15, 15, size))  # right edge is exclusive
        self.assertFalse(state.place())
        state.hover(31, 36, size)
        self.assertTrue(state.place())
        state.hover(11, 16, size)
        self.assertTrue(state.place())
        self.assertFalse(state.place())
        self.assertEqual([b.index for b in state.available()], [1])
        state.hover(21, 26, size)
        state.activate('b')
        self.assertIsNone(state.pending)
        self.assertFalse(state.place())
        self.assertEqual([b.index for b in state.available()], [1])
        state.hover(21, 26, size)
        self.assertTrue(state.place())
        self.assertEqual([b.index for b in state.layers()], [0, 1, 2])
        self.assertIn('/B/', state.layers()[1].texture)
        self.assertIn('/A/', state.layers()[0].texture)
        self.assertEqual(state.available(), ())

    def test_missing_coordinates_and_bad_records(self):
        text = config().replace('10\n20\n30', '10')
        self.assertEqual((parse_palace(text)[0].buildings[1].x, parse_palace(text)[0].buildings[1].y), (0, 0))
        for text in ('', config().replace('3 ; count', '4'),
                     config().replace('100', '10x'), config().replace('100', '0001'),
                     config().replace('ap.pcx', ''), config() + '\n#PVFNAME_A\n0'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_palace(text)
        with self.assertRaises(ValueError):
            PalaceState(parse_palace(config())).activate('missing')

    @unittest.skipUnless(os.environ.get('OPENCIV3_TEST_MEDIA'), 'Requires Civ3 media')
    def test_real_palace_configuration(self):
        root = Path(os.environ['OPENCIV3_TEST_MEDIA'])
        cultures = load_palace(root / 'Text/PalaceView.txt')
        self.assertEqual([c.name for c in cultures], ['american', 'european', 'mediterranean', 'mideast', 'asian'])
        self.assertTrue(all(len(c.buildings) == 17 for c in cultures))
        state = PalaceState(cultures)
        self.assertEqual([b.index for b in state.available()], [0, 9, 10])
        self.assertEqual(cultures[0].buildings[1].prerequisites, frozenset({9, 10}))
        self.assertEqual((cultures[0].buildings[1].x, cultures[0].buildings[1].y), (650, 360))
