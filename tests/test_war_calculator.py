from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
from random import Random
from subprocess import CompletedProcess, run
import sys
import unittest
from unittest.mock import patch

from civ3_ai.forecast_workers import forecast_workers
from civ3_ai.war_calculator import WarCalculator, war_forecast_input
from openciv3.city_production import create_city_unit
from openciv3.diplomacy_actions import MIN_WAR_TURNS, declare_war, establish_contact
from openciv3.extended_deals import ExtendedDeal
from openciv3.hydrology import is_water

import test_turn_phases


class WarCalculatorTests(unittest.TestCase):
    def test_import_needs_neither_the_game_ai_nor_strips(self):
        run([sys.executable, '-c', (
            'import sys\n'
            'from civ3_ai.war_calculator import WarCalculator\n'
            'assert "civ3_ai.league_ai" not in sys.modules\n'
            'assert "civ3_ai.campaign_planner" not in sys.modules'
        )], check=True)

    def test_discovery_prefers_the_standalone_worker_and_keeps_legacy_paths(self):
        candidates = {'war_calculator': ['standalone'], 'campaign_plan': ['legacy']}
        with (patch.dict('os.environ', {'OPENCIV3_WAR_FORECASTS': '1'}),
              patch('civ3_ai.war_calculator.forecast_workers',
                    side_effect=lambda mode, name: iter(candidates[name])),
              patch('civ3_ai.war_calculator.subprocess.run') as probe):
            probe.return_value = CompletedProcess([], 0, stdout='2\n')
            self.assertEqual(WarCalculator.discover(), WarCalculator('standalone'))
            self.assertEqual(probe.call_args.args[0], ['standalone', '--war-forecast-protocol'])
            self.assertEqual(probe.call_count, 1)

            probe.reset_mock()
            probe.side_effect = [CompletedProcess([], 0, stdout='1\n'), CompletedProcess([], 0, stdout='2\n')]
            self.assertEqual(WarCalculator.discover(), WarCalculator('legacy'))
            self.assertEqual([attempt.args[0][0] for attempt in probe.call_args_list], ['standalone', 'legacy'])

        with (patch.dict('os.environ', {'OPENCIV3_WAR_FORECASTS': 'custom-worker'}),
              patch('civ3_ai.forecast_workers.shutil.which', return_value='/resolved-worker') as locate,
              patch('civ3_ai.war_calculator.subprocess.run', return_value=CompletedProcess([], 0, stdout='2\n'))):
            self.assertEqual(WarCalculator.discover(), WarCalculator('/resolved-worker'))
        locate.assert_called_once_with('custom-worker')

    def test_run_passes_the_request_and_checks_the_response(self):
        request = {'war_forecast': {'offer': {'kind': 'war', 'partner': 1}}}
        report = {'turns': 24, 'front': 'unmapped', 'recommend': None, 'score_gain': None, 'samples': []}
        calculator = WarCalculator('standalone')
        with patch('civ3_ai.war_calculator.subprocess.run') as execute:
            execute.return_value = CompletedProcess([], 0, stdout=json.dumps(report))
            self.assertEqual(calculator.run(request), report)
            self.assertEqual(execute.call_args.args[0], ['standalone'])
            self.assertEqual(json.loads(execute.call_args.kwargs['input']), request)

            execute.return_value = CompletedProcess([], 0, stdout='{"recommend":true,"samples":[]}')
            with self.assertRaisesRegex(ValueError, 'incomplete war forecast'):
                calculator.run(request)

    def test_projection_preserves_sight_and_uses_the_scenario_peace_duration(self):
        game, city = test_turn_phases.TurnPhaseTests().fixture()
        owner = city.owner
        rival = next(p.civilization for p in game.players if p.included and not p.barbarian and p.civilization != owner)
        game.diplomacy.experimental = True
        establish_contact(game, owner, rival)
        declare_war(game, rival, owner, rng=Random(81))
        game.turn += MIN_WAR_TURNS + 10
        unknown = next(tile for tile in game.world.tiles if not is_water(tile)
                       and not game.scenario.rules.terrains[tile.overlay_terrain].impassable
                       and (tile.x, tile.y) not in game.visibility[owner].visible)
        own_unit = create_city_unit(game, city, 0)
        hidden = replace(own_unit, id=game.next_unit_id, owner=rival, x=unknown.x, y=unknown.y, fortified=True)
        peace = ExtendedDeal('peace', rival, owner, gold=200, duration=5)

        before = war_forecast_input(game, owner, rival, peace)
        game.units.append(hidden)
        game.players[rival].gold += 500
        self.assertEqual(war_forecast_input(game, owner, rival, peace), before)
        proposal = before['war_forecast']
        self.assertTrue(proposal['offer']['incoming'])
        self.assertEqual(proposal['offer']['duration'], game.scenario.rules.deal_duration)
        position = proposal['position']
        self.assertEqual(position['scenario']['civilizations'][proposal['offer']['partner']]['gold'], 200)

        game.visibility[owner].observe(game.world, {*game.visibility[owner].visible, (hidden.x, hidden.y)})
        after = war_forecast_input(game, owner, rival, peace)['war_forecast']['position']
        self.assertEqual(len(after['hit_points']), len(position['hit_points']) + 1)
        self.assertTrue(after['fortified'][-1])

        with self.assertRaisesRegex(ValueError, 'between the two civilizations'):
            war_forecast_input(game, owner, rival, replace(peace, requester=owner))

    def test_python_client_runs_a_battle_in_the_standalone_rust_calculator(self):
        executable = next(forecast_workers('1', 'war_calculator'), None)
        simulator = Path(__file__).resolve().parents[2] / 'OpenCiv3-Diplomacy-Sim'
        fixture = simulator / 'tests' / 'fixtures' / 'war_calculator.json'
        if executable is None or not fixture.is_file():
            self.skipTest('Build the sibling Rust war_calculator binary to run this integration test')
        calculator = WarCalculator(executable)
        request = json.loads(fixture.read_text(encoding='utf-8'))
        original = deepcopy(request)
        report = calculator.run(request)
        self.assertEqual(request, original)
        self.assertEqual(report, calculator.run(request))
        self.assertIs(report['recommend'], True)
        self.assertEqual([sample['assumed_reserves'] for sample in report['samples']], [0, 2, 4])
        self.assertTrue(all(sample['act']['cities'] > sample['hold']['cities'] for sample in report['samples']))

        campaign = request['war_forecast']['position']['scenario']['campaign']
        campaign['units'] = [
            {'owner': 0, 'site': 0, 'kind': 0},
            *[{'owner': 1, 'site': 1, 'kind': 1}] * 3,
        ]
        self.assertIs(calculator.run(request)['recommend'], False)
