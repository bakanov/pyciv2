from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openciv3.autosave import Autosaves
from openciv3.savegame import load
from openciv3.turn_controller import HumanTurn
import test_savegame


class AutosaveTests(unittest.TestCase):
    def next_turn(self, controller):
        game = controller.game
        game.turn += 1
        controller._human_turn = HumanTurn(game.human_player,game.turn,False)

    def test_zero_retention_keeps_initial_snapshot_and_disables_later_writes(self):
        game, controller = test_savegame.SaveGameTests().fixture()
        with TemporaryDirectory() as folder:
            auto = Autosaves(Path(folder),fresh_game=True)
            first = auto.perform(controller,0)
            self.assertIsNotNone(first)
            self.assertEqual(load(first).game,game)
            self.next_turn(controller)
            self.assertIsNone(auto.perform(controller,0))
            self.assertEqual(list(Path(folder).iterdir()),[first])

    def test_retains_turn_zero_and_latest_n_without_rewriting_same_turn(self):
        game, controller = test_savegame.SaveGameTests().fixture()
        with TemporaryDirectory() as folder:
            auto = Autosaves(Path(folder))
            auto.perform(controller,2)
            for _ in range(4):
                self.next_turn(controller)
                path = auto.perform(controller,2)
            self.assertEqual({path.name for path in Path(folder).iterdir()},
                             {'Auto-Turn-000.c7py','Auto-Turn-003.c7py','Auto-Turn-004.c7py'})
            before = path.read_bytes()
            game.players[game.human_player].gold += 1
            self.assertIsNone(auto.perform(controller,2))
            self.assertEqual(path.read_bytes(),before)

    def test_failed_write_never_prunes_and_can_be_retried(self):
        _, controller = test_savegame.SaveGameTests().fixture()
        with TemporaryDirectory() as folder:
            auto = Autosaves(Path(folder),fresh_game=True)
            old = Path(folder)/'Auto-Turn-012.c7py'
            old.write_bytes(b'old game')
            with patch('openciv3.autosave.save',side_effect=OSError('disk full')):
                with self.assertRaises(OSError): auto.perform(controller,1)
            self.assertEqual(old.read_bytes(),b'old game')
            self.assertTrue(auto.fresh_game)
            auto.perform(controller,1)
            self.assertFalse(old.exists())

    def test_new_game_clears_only_owned_autosaves_after_success(self):
        _, controller = test_savegame.SaveGameTests().fixture()
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ('Auto-Turn-001.c7py','manual.c7py','legacy.json','Auto-Turn-no.c7py'):
                (root/name).write_bytes(b'keep unless owned')
            (root/'Auto-Turn-007.c7py').symlink_to(root/'manual.c7py')
            Autosaves(root,fresh_game=True).perform(controller,1)
            self.assertFalse((root/'Auto-Turn-001.c7py').exists())
            for name in ('manual.c7py','legacy.json','Auto-Turn-no.c7py','Auto-Turn-007.c7py'):
                self.assertTrue((root/name).exists())

    def test_rewinding_preserves_new_snapshot_and_disabled_retention_prunes_later_saves(self):
        _, controller = test_savegame.SaveGameTests().fixture()
        with TemporaryDirectory() as folder:
            root = Path(folder)
            auto = Autosaves(root)
            auto.perform(controller,2)
            for _ in range(3):
                self.next_turn(controller)
                auto.perform(controller,2)
            controller.game.turn = 1
            controller._human_turn = HumanTurn(controller.game.human_player,1,False)
            Autosaves(root).perform(controller,1)
            self.assertEqual({path.name for path in root.iterdir()}, {'Auto-Turn-000.c7py','Auto-Turn-001.c7py'})
            self.next_turn(controller)
            Autosaves(root).perform(controller,0)
            self.assertEqual({path.name for path in root.iterdir()}, {'Auto-Turn-000.c7py'})

    def test_requires_active_turn_before_touching_files(self):
        _, controller = test_savegame.SaveGameTests().fixture()
        controller.end_human_turn(turn=controller.game.turn)
        with TemporaryDirectory() as folder:
            with self.assertRaises(ValueError): Autosaves(Path(folder)).perform(controller,2)
            self.assertEqual(list(Path(folder).iterdir()),[])
