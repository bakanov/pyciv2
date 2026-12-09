from dataclasses import replace
from io import StringIO
from random import Random
import unittest

from civ3_console.native_api import debug_units, execute, submit_trade
from civ3_console.session import ConsoleSession
from civ3_console.terminal import run_session
from openciv3.scenario_model import CITY_ELIMINATION
from openciv3.turn_controller import TurnController
from openciv3.unit_rules import UnitStrategy
from openciv3.victory import VictoryKind
from openciv3.victory_report import victory_report
import test_combat
import test_human_cities
import test_human_founding
import test_human_worker_orders
import test_trading
import test_turn_phases
import test_victory


class ConsoleCampaignTests(unittest.TestCase):
    def test_trade_submission_rejects_overpayment_with_gold_returned(self) -> None:
        game, human, rival = test_trading.TradingTests().fixture()
        human.skip_first_turn = human.has_played_current_turn = False
        session = ConsoleSession(TurnController(game, Random(0)))
        session.advance_to_human()
        command = f'trade-propose {game.turn} {rival.civilization} 0 0 -1 1500 0 - - 1000 0 3 -'
        with self.assertRaisesRegex(ValueError, 'too one-sided'):
            submit_trade(session, command)
        self.assertEqual((human.gold, rival.gold), (10000, 10000))
        self.assertNotIn(3, human.known_technologies)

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

    def test_production_menu_merges_ai_variants_and_selects_distinct_units_by_index(self):
        game, city, controls, request = test_human_cities.HumanCityTests().fixture()
        rules = game.scenario.rules
        hunter = replace(rules.units[0], name='Hunter', strategies=UnitStrategy.OFFENSE, other_strategy=-1)
        game.scenario.rules = replace(rules, units=(hunter,
            replace(hunter, strategies=UnitStrategy.DEFENSE, other_strategy=0),
            replace(hunter, attack=hunter.attack + 1),
            replace(hunter, strategies=UnitStrategy.FLAG, other_strategy=0)))
        options = [option for option in controls.options(request) if option.kind == 'unit']
        self.assertEqual([(option.index, option.name) for option in options],
                         [(0, 'Hunter'), (2, 'Hunter'), (3, 'Hunter')])
        session = ConsoleSession(controls.controller)
        prefix = f'produce-choice {city.id}'
        for index in (2, 3, 0):
            session, message = execute(session, f'{prefix} {request.turn} unit {index}')
            self.assertIn('produces Hunter', message)
            self.assertEqual(city.producing_unit, index)
        with self.assertRaisesRegex(ValueError, 'can no longer be produced'):
            execute(session, f'{prefix} {request.turn} unit 1')
        with self.assertRaisesRegex(ValueError, 'current turn'):
            execute(session, f'{prefix} {request.turn + 1} unit 2')
        self.assertEqual(city.producing_unit, 0)

    def test_console_worker_job_uses_normal_rules(self) -> None:
        game, worker, controls = test_human_worker_orders.HumanWorkerOrderTests().fixture()
        session = ConsoleSession(controls.controller)
        session.execute(f"select {worker.id}")
        name = controls.worker_choices()[0].name
        self.assertEqual(session.execute(f"work {name}"), f"{name} started")
        self.assertIsNotNone(worker.worker_job)

    def test_unit_diagnostics_do_not_assign_settler_missions(self) -> None:
        _, settler, controls = test_human_founding.HumanFoundingTests().fixture()
        session = ConsoleSession(controls.controller)
        self.assertIsNone(settler.settler_mission)
        self.assertIn(f"plan {settler.id}: build_city", debug_units(session))
        self.assertIsNone(settler.settler_mission)

    def test_autoplay_runs_multiple_turns_and_batch_mode(self) -> None:
        game, city = test_turn_phases.TurnPhaseTests().fixture()
        game.scenario.options = replace(game.scenario.options, victory_flags=0, turn_limit=10000)
        session = ConsoleSession(TurnController(game, Random(0)))
        session.advance_to_human()
        result = session.execute("auto 3")
        self.assertIn("Autoplay completed 3 turns", result)
        self.assertEqual(game.turn, 3)

        output = StringIO()
        self.assertTrue(run_session(session, StringIO(), output, initial=("status", "victory"), interactive=False))
        self.assertIn("Turn 3", output.getvalue())

        output = StringIO()
        self.assertFalse(run_session(session, StringIO(), output, initial=("auto 0", "victory"), interactive=False))
        self.assertIn("Error: Autoplay requires", output.getvalue())
        self.assertNotIn("civ3> victory", output.getvalue())

    def test_console_can_reach_and_report_victory(self) -> None:
        game, city = test_victory.VictoryTests().fixture()
        game.scenario.options = replace(game.scenario.options, victory_flags=8)
        session = ConsoleSession(TurnController(game, Random(0)))
        session.advance_to_human()
        result = session.execute("auto 1")
        self.assertIn("Game over", result)
        self.assertEqual(game.winner.kind, VictoryKind.CONQUEST)
        self.assertIn("wins by conquest", session.execute("victory"))

    def test_city_losses_are_visible_for_known_civilizations(self) -> None:
        game, city = test_victory.VictoryTests().fixture()
        owner = city.owner
        rival = next(p for p in game.players if not p.barbarian and p.civilization != owner)
        rival.included = True
        name = game.scenario.civilizations[rival.civilization].name
        game.scenario.options = replace(game.scenario.options, victory_flags=CITY_ELIMINATION)
        game.players[owner].contacts.clear()
        session = ConsoleSession(TurnController(game, Random(0)))

        self.assertNotIn(name, session.execute("victory"))
        self.assertEqual(victory_report(game, owner).sections[0].rows[0][-2:], ('', ''))
        game.players[owner].contacts.add(rival.civilization)
        self.assertIn(f"{name} city losses: 0/1", session.execute("victory"))
        self.assertEqual(victory_report(game, owner).sections[0].rows[0][-2:], (name, '0'))
