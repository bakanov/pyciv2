import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from openciv3.quick_start import load_quick_start
from openciv3.settings import Settings
from openciv3.world_shape import Landform
from openciv3.world_vegetation import Climate
from openciv3.world_biomes import Temperature
from openciv3.world_elevation import WorldAge


class QuickStartTests(unittest.TestCase):
    def test_missing_media_has_actionable_error(self):
        with tempfile.TemporaryDirectory() as directory:
            settings=Settings(Path(directory)/'settings.ini')
            with patch.dict(os.environ, {'CIV3_HOME': '', 'HOME': directory, 'XDG_DATA_HOME': directory}), \
                    self.assertRaisesRegex(ValueError, 'Configure'):
                load_quick_start(settings,42)
            settings.set('locations','civ3InstallDir',directory)
            with self.assertRaisesRegex(FileNotFoundError,'conquests.biq'):
                load_quick_start(settings,42)

    @unittest.skipUnless(os.environ.get('OPENCIV3_TEST_MEDIA'),'Requires Conquests rules')
    def test_saved_preferences_defaults_and_opponent_padding(self):
        with tempfile.TemporaryDirectory() as directory:
            settings=Settings(Path(directory)/'settings.ini')
            settings.set('locations','civ3InstallDir',os.environ['OPENCIV3_TEST_MEDIA'])
            draft=load_quick_start(settings,42)
            self.assertEqual(draft.world.size.width,100)
            self.assertEqual(draft.world.size.civilization_count,8)
            self.assertEqual(draft.players.opponents,('Random',)*7)
            country=draft.definition.playable[-1].name
            level=draft.definition.difficulties[-1].name
            values={'Civilization':country,'Difficulty':level,'Landform':'Archipelago',
                    'OceanCoverage':'Percent_60','Age':'Billion_5','Climate':'Wet',
                    'Temperature':'Warm','BarbarianActivity':'None','Opponents':' NONE | Random | missing '}
            for key,value in values.items(): settings.set('LastGame',key,value)
            settings.set('Rules','AllowConquestVictory',False)
            settings.set('Rules','AllowDominationVictory',True)
            saved=load_quick_start(settings,123)
            self.assertEqual(saved.world.seed,123)
            self.assertEqual((saved.world.landform,saved.world.ocean_percent,saved.world.age),
                             (Landform.ARCHIPELAGO,60,WorldAge.FIVE_BILLION))
            self.assertEqual((saved.world.climate,saved.world.temperature,saved.world.barbarian_activity),
                             (Climate.WET,Temperature.WARM,-1))
            self.assertEqual((saved.players.civilization,saved.players.difficulty),(country,level))
            self.assertEqual(saved.players.opponents,('NONE','Random','missing','Random','Random','Random','Random'))
            self.assertEqual(saved.players.victory_flags & 9,1)
            self.assertFalse(settings.path.exists())
