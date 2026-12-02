import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from openciv3.atlas import crop_region
from openciv3.media import MediaCatalog
from openciv3.pcx import Pcx
from openciv3.pedia import PediaIcons
from openciv3.settings import Settings

PROJECT = Path(__file__).resolve().parents[1] / 'C7'


class AtlasCatalogTests(unittest.TestCase):
    def test_catalog_uses_original_atlas_paths(self):
        with TemporaryDirectory() as directory:
            settings = Settings(Path(directory) / 'C7.ini')
            catalog = MediaCatalog(PROJECT, settings)
            unit = catalog.atlas_texture('unit_icons', 15)
            self.assertEqual(unit.path, 'Art/Units/units_32.pcx')
            self.assertEqual(unit.crop, (34, 34, 32, 32))
            resource = catalog.atlas_texture('resources.large', 7)
            self.assertEqual(resource.crop, (50, 50, 50, 50))
            self.assertFalse(resource.shadows)
            portrait = catalog.atlas_texture('advisor_heads', era=2, kind='Happy', path_key='culture_path')
            self.assertEqual(portrait.crop, (1, 340, 149, 110))
            self.assertFalse(portrait.shadows)

    @unittest.skipUnless(os.environ.get('OPENCIV3_TEST_MEDIA'), 'Civ III media not configured')
    def test_missing_conquests_leader_entries_use_original_portrait_files(self):
        with TemporaryDirectory() as directory:
            settings = Settings(Path(directory) / 'C7.ini')
            settings.set('locations', 'civ3InstallDir', os.environ['OPENCIV3_TEST_MEDIA'])
            catalog = MediaCatalog(PROJECT, settings)
            omitted = PediaIcons()
            leaders = {
                'RACE_SUMERIA': 'x2_Gilgamesh advisor.pcx',
                'RACE_HATTI': 'x2_Mursilis advisor.pcx',
                'RACE_DUTCH': 'x2_William advisor.pcx',
                'RACE_PORTUGAL': 'x2_Henry advisor.pcx',
                'RACE_BYZANTINES': 'x2_Theodora advisor.pcx',
                'RACE_INCANS': 'x2_Pachacuti advisor.pcx',
                'RACE_MAYANS': 'x2_Smoke-Jaguar_advisor.pcx',
            }
            for entry, name in leaders.items():
                with self.subTest(entry=entry):
                    path = omitted.leader_portrait(entry)
                    self.assertIsNotNone(path)
                    original = catalog.resolve(path)
                    self.assertEqual(original.name.casefold(), name.casefold())
                    pcx = Pcx.decode(original.read_bytes())
                    for era in range(4):
                        width, height, _ = pcx.rgba(crop_region('leader', 0, era))
                        self.assertEqual((width, height), (115, 115))

            catalog.mod_paths = ['Napoleonic Europe']
            pedia = PediaIcons.load_layers(catalog.resolve_all('Text/PediaIcons.txt'))
            path = pedia.leader_portrait('race_portugal')
            self.assertIsNotNone(path)
            self.assertEqual(catalog.resolve(path).name.casefold(), 'portuguese_all.pcx')

    def test_validation_and_no_catalog_mutation(self):
        with TemporaryDirectory() as directory:
            catalog = MediaCatalog(PROJECT, Settings(Path(directory) / 'C7.ini'))
            before = repr(catalog.textures)
            catalog.atlas_texture('unit_icons', 1)
            self.assertEqual(repr(catalog.textures), before)
            with self.assertRaises(ValueError):
                catalog.atlas_texture('advisor_heads', path_key='missing')
            with self.assertRaises(ValueError):
                catalog.atlas_texture('credits.background')
            with self.assertRaises(KeyError):
                catalog.atlas_texture('missing')
