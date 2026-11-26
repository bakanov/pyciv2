from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from openciv3.media import MediaCatalog
from openciv3.settings import Settings

PROJECT = Path(__file__).resolve().parents[1] / 'C7'


class AtlasCatalogTests(unittest.TestCase):
    def test_classic_and_standalone_use_catalog_paths(self):
        with TemporaryDirectory() as directory:
            settings = Settings(Path(directory) / 'C7.ini')
            settings.set('locations', 'useStandaloneMode', False)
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
            settings.set('locations', 'useStandaloneMode', True)
            catalog.reload()
            self.assertEqual(catalog.atlas_texture('unit_icons', 15).path, 'Art/Units/units_32.png')
            self.assertEqual(catalog.atlas_texture('resources.large', 7).path, 'Art/resources.png')
            self.assertEqual(catalog.atlas_texture('resources.large', 7).crop, resource.crop)
            self.assertFalse(catalog.atlas_texture('resources.large', 7).shadows)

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
