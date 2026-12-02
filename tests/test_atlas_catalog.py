from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from openciv3.media import MediaCatalog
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
