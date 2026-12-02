from dataclasses import replace
import os
from pathlib import Path
import tempfile
import unittest

from openciv3.flic import Flic
from openciv3.media import MediaCatalog
from openciv3.pedia import PediaIcons
from openciv3.settings import Settings
from openciv3.unit_media import UnitMedia, art_name, frame_layers


class UnitMediaTests(unittest.TestCase):
    def test_missing_mod_animation_falls_back_without_replacing_overrides(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = Settings(root/'settings.ini')
            settings.set('locations', 'civ3InstallDir', str(root))
            mod = root/'Conquests/Scenarios/Partial/Text'
            base = root/'Conquests/Text'
            mod.mkdir(parents=True)
            base.mkdir(parents=True)
            (mod/'PediaIcons.txt').write_text(
                '#ANIMNAME_PRTO_Settler\nMod Settler\n#ANIMNAME_PRTO_Worker_ERAS_Modern\nMod Worker\n',
            )
            (base/'PediaIcons.txt').write_text(
                '#ANIMNAME_PRTO_Settler\nBase Settler\n#ANIMNAME_Clubman\nClubman\n'
                '#ANIMNAME_PRTO_Worker_ERAS_Ancient\nBase Worker\n#RACE_ROME\nvictory.pcx\nportrait.pcx\n',
            )
            catalog = MediaCatalog(Path(__file__).resolve().parents[1]/'C7', settings)
            catalog.mod_paths = ['Partial']
            media = UnitMedia(catalog)
            unit = root / 'Art/Units/Mod Settler'
            unit.mkdir(parents=True)
            (unit / 'Mod Settler.ini').write_text(
                '11:27 AM 5/10/2002[Speed]\nNormal Speed=225\n'
                '[Animations]\nDEFAULT=Idle.flc\nATTACK1=Missing.flc\n'
                '[Sound Effects]\nFORTIFY\n')
            (unit / 'Idle.flc').touch()
            override = mod.parent / 'Art/Units/Mod Settler'
            override.mkdir(parents=True)
            (override / 'Mod Settler.ini').write_text(
                '[Animations]\nDEFAULT=..\\Shared\\Missing.flc\nRUN=Walking.flc\n')
            (override / 'Walking.flc').touch()
            self.assertEqual(media.animation_path('Mod Settler', 'RUN'), override / 'Walking.flc')
            self.assertEqual(media.animation_path('Mod Settler', 'ATTACK1'), unit / 'Idle.flc')
            self.assertEqual(art_name(media.pedia, 'PRTO_Settler'), 'Mod Settler')
            self.assertEqual(art_name(media.pedia, 'Clubman'), 'Clubman')
            self.assertEqual(art_name(media.pedia, 'PRTO_Worker'), 'Mod Worker')
            self.assertEqual(media.pedia.leader_portraits['RACE_ROME'], 'portrait.pcx')
            self.assertEqual(catalog.resolve('Text/PediaIcons.txt'), mod/'PediaIcons.txt')
            self.assertEqual(catalog.resolve_all('Text/PediaIcons.txt'), (mod/'PediaIcons.txt', base/'PediaIcons.txt'))

    def test_localized_art_and_animation_names_use_the_detected_encoding(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = Settings(root / 'settings.ini')
            settings.set('locations', 'civ3InstallDir', str(root))
            text = root / 'Conquests/Text'
            text.mkdir(parents=True)
            (text / 'PediaIcons.txt').write_text('#ANIMNAME_PRTO_Settler\nПоселенец\n', encoding='cp1251')
            unit = root / 'Art/Units/Поселенец'
            unit.mkdir(parents=True)
            (unit / 'Поселенец.ini').write_text('[Animations]\nDEFAULT=Покой.flc\n', encoding='cp1251')
            (unit / 'Покой.flc').touch()
            catalog = MediaCatalog(Path(__file__).resolve().parents[1] / 'C7', settings)
            media = UnitMedia(catalog)

            name = art_name(media.pedia, 'PRTO_Settler')
            self.assertEqual(name, 'Поселенец')
            self.assertEqual(media.animation_path(name), unit / 'Покой.flc')

    def test_art_variations_prioritize_captive_then_era(self):
        pedia = PediaIcons.parse('#ANIMNAME_PRTO_Worker\nWorker\n#ANIMNAME_PRTO_Worker_ERAS_Modern\nModern Worker\n#ANIMNAME_PRTO_Worker_ERAS_Ancient_SLAVE\nSlave\n')
        self.assertEqual(art_name(pedia,'PRTO_Worker'), 'Worker')
        self.assertEqual(art_name(pedia,'PRTO_Worker',era='ERAS_Modern'), 'Modern Worker')
        self.assertEqual(art_name(pedia,'PRTO_Worker',era='ERAS_Modern',captive_worker=True), 'Slave')
        with self.assertRaises(ValueError):
            art_name(pedia,'PRTO_Missing')

    @unittest.skipUnless(os.environ.get('OPENCIV3_TEST_MEDIA'), 'Civ III media not configured')
    def test_shared_sound_sequences_use_samples_from_the_referenced_unit(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings(Path(directory) / 'settings.ini')
            settings.set('locations', 'civ3InstallDir', os.environ['OPENCIV3_TEST_MEDIA'])
            catalog = MediaCatalog(Path(__file__).resolve().parents[1] / 'C7', settings)
            media = UnitMedia(catalog)

            cases = (
                ('P-51 Mustang', 'ATTACK1', 'fighter', {'fighteratck.wav'}),
                ('Worker Industrial Ages', 'RUN', 'worker modern times', {'workrunfoot1.wav', 'workrunfoot2.wav'}),
            )
            for unit, action, sound_directory, expected in cases:
                with self.subTest(unit=unit, action=action):
                    samples = [catalog.resolve(cue.path) for cue in media.sound_cues(unit, action)]
                    self.assertEqual({sample.parent.name.casefold() for sample in samples}, {sound_directory})
                    self.assertEqual({sample.name.casefold() for sample in samples}, expected)

    def test_unit_thumbnail_prefers_era_override_and_retains_biq_default(self):
        pedia = PediaIcons.parse('#UNITICON_PRTO_Worker_ERAS_Modern_Times\n99\n')
        self.assertEqual(pedia.unit_icon('PRTO_Worker', 12, era='ERAS_Modern_Times'), 99)
        self.assertEqual(pedia.unit_icon('PRTO_Worker', 12, era='ERAS_Ancient_Times'), 12)

    def test_layers_preserve_shading_transparency_and_palette_boundaries(self):
        palette = bytes((100,120,140)) * 256
        indices = bytes((0,15,16,17,62,63,64,224,239,240,254,255))
        flic = Flic(len(indices),1,240,240,0,0,100,500,palette,((indices,),)*8)
        base,tint = frame_layers(flic,white_palette=bytes((20,30,40))*256)
        for position in (0,1,2,4):
            self.assertEqual(base[position*4:position*4+4],bytes(4))
            self.assertEqual(tint[position*4:position*4+4],bytes((20,30,40,255)))
        self.assertEqual(base[12:16],bytes((100,120,140,255)))
        self.assertEqual(base[28:],bytes((255,255,255,0,255,255,255,255,0,0,0,240,0,0,0,16,0,0,0,0)))
        self.assertEqual(frame_layers(flic)[1][:4],b'\xff'*4)
        single_facing = replace(flic, animations=flic.animations[:1])
        self.assertEqual(frame_layers(single_facing, 'N'), frame_layers(single_facing, 'SW'))
        two_facings = replace(flic, animations=flic.animations[:2])
        self.assertEqual(frame_layers(two_facings, 'NW'), frame_layers(two_facings, 'SW'))
        with self.assertRaises(ValueError):
            frame_layers(flic,frame=-1)
        with self.assertRaises(ValueError):
            frame_layers(replace(flic,animations=()),direction='SE')

    @unittest.skipUnless(os.environ.get('OPENCIV3_TEST_MEDIA'), 'Civ III media not configured')
    def test_real_animation_resolution_and_action_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings(Path(directory)/'settings.ini')
            settings.set('locations','civ3InstallDir',os.environ['OPENCIV3_TEST_MEDIA'])
            catalog = MediaCatalog(Path(__file__).resolve().parents[1]/'C7',settings)
            media = UnitMedia(catalog)
            name = art_name(media.pedia,'PRTO_Tank')
            self.assertEqual(name,'Tank')
            self.assertEqual(media.animation_path(name,'WALK'),media.animation_path(name))
            default = media.animation(name)
            self.assertIs(default,media.animation(name,'WALK'))
            self.assertEqual(len(media.animation(name,'RUN').animations[0]),14)
            swing = media.sound_cues('Warrior', 'ATTACK1')
            self.assertTrue(any(cue.delay > 0 for cue in swing))
            self.assertTrue(all(catalog.resolve(cue.path).suffix.casefold() == '.wav' for cue in swing))
            death, = media.sound_cues('Warrior', 'DEATH')
            self.assertEqual(death.delay, 0)
            self.assertEqual(catalog.resolve(death.path).name.casefold(), 'warriordeath.wav')
            for effect in ('hit', 'hit2', 'hit3', 'hit5', 'miss', 'water miss'):
                clip, sound = media.trajectory(effect)
                self.assertGreater(len(clip.animations[0]), 1)
                self.assertTrue(catalog.resolve(sound).is_file())
            self.assertIsNotNone(media.white_palette)
            base,tint = frame_layers(default,white_palette=media.white_palette)
            self.assertEqual(len(base),default.width*default.height*4)
            self.assertTrue(any(tint[3::4]))
