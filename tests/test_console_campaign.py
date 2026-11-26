from dataclasses import replace
from io import StringIO
from random import Random
import unittest

from civ3_console import ConsoleSession
from openciv3.turn_controller import TurnController
from openciv3.victory import VictoryKind
import test_combat
import test_human_cities
import test_human_founding
import test_human_worker_orders
import test_turn_phases
import test_victory


class ConsoleCampaignTests(unittest.TestCase):
    def test_console_attack_resolves_real_combat(self) -> None:
        game, attacker, defender = test_combat.CombatTests().fixture()
        game.players[attacker.owner].skip_first_turn = False
        game.players[attacker.owner].has_played_current_turn = False
        controller = TurnController(game, test_combat.FixedRandom([0, 0, 0.5, 0, 0]))
        session = ConsoleSession(controller)
        session.advance_to_human()
        session.execute(f"select {attacker.id}")
        result = session.execute(f"attack {defender.x} {defender.y}")
        self.assertIn("combat defender_killed", result)
        self.assertNotIn(defender, game.units)

    def test_console_city_production_and_settler_commands(self) -> None:
        game, city, controls, request = test_human_cities.HumanCityTests().fixture()
        session = ConsoleSession(controls.controller)
        self.assertIn("production options", session.execute(f"produce {city.id}"))
        self.assertIn("produces Wealth", session.execute(f"produce {city.id} Wealth"))
        self.assertIsNotNone(city.producing_inflow)

        founded_game, settler, unit_controls = test_human_founding.HumanFoundingTests().fixture()
        founded = ConsoleSession(unit_controls.controller)
        founded.execute(f"select {settler.id}")
        self.assertEqual(founded.execute("found Console City"), "Founded Console City at (10,10)")
        self.assertNotIn(settler, founded_game.units)

    def test_console_worker_job_uses_normal_rules(self) -> None:
        game, worker, controls = test_human_worker_orders.HumanWorkerOrderTests().fixture()
        session = ConsoleSession(controls.controller)
        session.execute(f"select {worker.id}")
        name = controls.worker_choices()[0].name
        self.assertEqual(session.execute(f"work {name}"), f"{name} started")
        self.assertIsNotNone(worker.worker_job)

    def test_autoplay_runs_multiple_turns_and_batch_mode(self) -> None:
        game, city = test_turn_phases.TurnPhaseTests().fixture()
        game.scenario.options = replace(game.scenario.options, victory_flags=0, turn_limit=10000)
        session = ConsoleSession(TurnController(game, Random(0)))
        session.advance_to_human()
        result = session.execute("auto 3")
        self.assertIn("Autoplay completed 3 turns", result)
        self.assertEqual(game.turn, 3)

        output = StringIO()
        session.run(StringIO(), output, initial=("status", "victory"), interactive=False)
        self.assertIn("Turn 3", output.getvalue())

    def test_console_can_reach_and_report_victory(self) -> None:
        game, city = test_victory.VictoryTests().fixture()
        game.scenario.options = replace(game.scenario.options, victory_flags=8)
        session = ConsoleSession(TurnController(game, Random(0)))
        session.advance_to_human()
        result = session.execute("auto 1")
        self.assertIn("Game over", result)
        self.assertEqual(game.winner.kind, VictoryKind.CONQUEST)
        self.assertIn("wins by conquest", session.execute("victory"))
