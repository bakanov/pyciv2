from dataclasses import replace
from pathlib import Path
from random import Random
import tempfile
import unittest

from civ3_console.session import ConsoleSession
from civ3_console.__main__ import PersistentConsoleSession
from openciv3.savegame import load
from openciv3.turn_controller import TurnController
import test_research
import test_turn_phases


class ConsoleTests(unittest.TestCase):
    def test_inspection_research_and_round_use_engine_commands(self) -> None:
        game, player = test_research.ResearchTests().fixture()
        player.skip_first_turn = False
        player.has_played_current_turn = False
        session = ConsoleSession(TurnController(game, Random(1)))
        self.assertIn("Human turn 0 ready", session.advance_to_human())
        self.assertIn("Treasury", session.execute("status"))
        self.assertIn("Available", session.execute("research"))
        request = session.research.open()
        target = session.research.options(request)[0]
        name = game.scenario.rules.technologies[target].name
        self.assertIn(name, session.execute(f"research {name}"))
        self.assertEqual(player.researching, target)
        self.assertIn("Text map", session.execute("map"))
        self.assertIn("No persistent AI unit plans", session.execute("plans"))

    def test_round_and_save_restore_preserve_console_state(self) -> None:
        game, city = test_turn_phases.TurnPhaseTests().fixture()
        game.scenario.options = replace(game.scenario.options, victory_flags=0, turn_limit=10000)
        session = PersistentConsoleSession(TurnController(game, Random(0)))
        session.advance_to_human()
        self.assertIn(city.name, session.execute("cities"))
        self.assertIn("Human turn 1 ready", session.execute("end"))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "console.c7py"
            self.assertIn("Saved", session.execute(f"save {path}"))
            restored = ConsoleSession(load(path))
            self.assertEqual(restored.game.turn, 1)
            self.assertIn("Human turn 1 ready", restored.advance_to_human())
            self.assertIn(city.name, restored.execute("cities"))

    def test_invalid_commands_return_errors_through_run(self) -> None:
        game, player = test_research.ResearchTests().fixture()
        player.skip_first_turn = False
        player.has_played_current_turn = False
        session = ConsoleSession(TurnController(game, Random(1)))
        with self.assertRaisesRegex(ValueError, "Unknown command"):
            session.execute("not-a-command")
