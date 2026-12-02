import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openciv3.codex import Codex
from openciv3.scenario_model import ScenarioDefinition


class CodexTests(unittest.TestCase):
    def test_paragraphs_links_and_description(self):
        codex = Codex.parse(
            '; comment\n#GCON_Test \nTest concept\n^\n'
            '^A $LINK<worker=PRTO_Worker > can build\n'
            'a road.\n^Another paragraph.\n'
            '#DESC_GCON_Test\n^{Details}\n^A description.\n'
        )
        self.assertEqual(list(codex.entries), ['GCON_Test'])
        entry = codex.entries['GCON_Test']
        self.assertEqual(entry.display_name, 'Test concept')
        self.assertEqual(entry.body, 'A [worker](key:PRTO_Worker) can build a road.\n\nAnother paragraph.')
        self.assertEqual(entry.description, '## Details\n\nA description.')
        self.assertEqual(entry.summary, 'A worker can build a road.')
        self.assertIn('Details\n\nA description.', entry.article)

    def test_concept_index_and_tabular_rows(self):
        codex = Codex.parse(
            '#GAME_CONCEPTS_KEYS\nGCON_Test\n#GAME_CONCEPTS\n^\n'
            '#GCON_Test\n\n^\n^{Heading\tValue}\n^Row\tData\n'
        )
        self.assertEqual(codex.concept_keys, ['GCON_Test'])
        self.assertNotIn('GAME_CONCEPTS', codex.entries)
        entry = codex.entries['GCON_Test']
        self.assertEqual(entry.display_name, '')
        self.assertEqual(entry.body, '{Heading\tValue}\n\nRow\tData')
        self.assertIsNone(Codex.parse('').entries.get('MISSING'))

    def test_layer_order_and_mixed_windows_code_pages(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            override = root / 'scenario.txt'
            base = root / 'base.txt'
            override.write_bytes('#GCON_Test\n^“Élan”\n'.encode('cp1252'))
            base.write_bytes('#GCON_Test\n^Основной текст\n#PRTO_Worker\n^Рабочий строит дороги\n'.encode('cp1251'))
            codex = Codex.load_layers((root / 'missing.txt', override, base))
        self.assertEqual(codex.entries['GCON_Test'].body, '“Élan”')
        self.assertEqual(codex.entries['PRTO_Worker'].body, 'Рабочий строит дороги')

    @unittest.skipUnless(os.environ.get('OPENCIV3_TEST_MEDIA'), 'Local Civ III media is required')
    def test_real_civilopedia_and_scenario_keys(self):
        root = Path(os.environ['OPENCIV3_TEST_MEDIA']) / 'Conquests'
        codex = Codex.load_layers((root / 'Text/Civilopedia.txt',))
        self.assertGreater(len(codex.entries), 400)
        self.assertTrue(codex.concept_keys)
        self.assertNotIn('GAME_CONCEPTS', codex.entries)
        for key in ('PRTO_Settler', 'BLDG_Barracks', 'RACE_AMERICAN', 'GCON_Enslavement'):
            self.assertIn(key, codex.entries)
        self.assertTrue(codex.entries['TECH_Advanced_Flight'].description)
        self.assertTrue(codex.entries['BLDG_Walls'].article)
        hotkeys = codex.entries['GCON_Hotkeys_Units']
        self.assertIn('\t', hotkeys.body)
        self.assertIn('\t', hotkeys.description)

        scenario = ScenarioDefinition.load(root / 'Scenarios/2 MP Rise of Rome.biq', root / 'conquests.biq')
        units = scenario.rules.units
        self.assertGreater(sum(unit.civilopedia_entry in codex.entries for unit in units), len(units) // 2)
        self.assertTrue(all(unit.civilopedia_entry for unit in units))
        self.assertTrue(all(building.civilopedia_entry for building in scenario.rules.buildings))
        self.assertTrue(all(civ.civilopedia_entry for civ in scenario.civilizations))
