from dataclasses import replace
import json
import os
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from civ3_ai.civilization_ai import MissionTask
from civ3_ai.defender_ai import DefensePlan
from openciv3.game_state import GameState
from openciv3.pathfinding import UnitPath
from openciv3.rules import WorkerJob
from openciv3.save_codec import decode, encode
from openciv3.savegame import dumps, loads, save, load
from openciv3.scenario_model import REGICIDE, ScenarioDefinition
from openciv3.turn_controller import TurnController, HumanTurn
import test_turn_controller
import test_production_eligibility


class SaveGameTests(unittest.TestCase):
    def fixture(self):
        game, controller = test_turn_controller.TurnControllerTests().fixture()
        self.assertIsInstance(controller.advance(), HumanTurn)
        return game, controller

    def test_round_trip_is_independent_and_preserves_rng_and_plans(self):
        game, controller = self.fixture()
        game.players[game.human_player].golden_age_turns = 7
        game.next_unit_id = 200
        game.next_city_id = 300
        game.cleared_forests.add((4,4))
        controller.rng.gauss(0,1)  # Preserve the cached second Gaussian too.
        controller.ai.plans[42] = DefensePlan(UnitPath((4,4),((2,2),(4,4)),True,2.5),0)
        controller.ai.plans[43] = MissionTask.SETTLER
        restored = loads(dumps(controller))
        self.assertEqual(restored.game,game)
        self.assertIs(restored.game.world,restored.game.scenario.world)
        self.assertEqual(restored.ai.plans,controller.ai.plans)
        self.assertEqual(restored.rng.getstate(),controller.rng.getstate())
        self.assertEqual(restored.advance(),controller.human_turn)
        restored.game.players[game.human_player].gold += 1
        self.assertNotEqual(restored.game.players,game.players)
        self.assertEqual(restored.rng.gauss(0,1),controller.rng.gauss(0,1))

    def test_restored_controller_produces_identical_next_round(self):
        game, controller = self.fixture()
        restored = loads(dumps(controller))
        controller.end_human_turn(turn=game.turn)
        restored.end_human_turn(turn=restored.game.turn)
        for _ in range(len(game.players)+3):
            first, second = controller.advance(),restored.advance()
            self.assertEqual(first,second)
            if isinstance(first,HumanTurn):
                break
        else:
            self.fail('No next human turn')
        self.assertEqual(restored.game,game)
        self.assertEqual(restored.rng.getstate(),controller.rng.getstate())
        self.assertEqual(restored.ai.plans,controller.ai.plans)

    def test_atomic_file_round_trip_and_failed_replace_preserves_existing_save(self):
        game, controller = self.fixture()
        with TemporaryDirectory() as directory:
            path = Path(directory)/'save.c7py'
            save(controller,path)
            before = path.read_bytes()
            self.assertEqual(load(path).game,game)
            game.players[game.human_player].gold += 1
            with patch('openciv3.savegame.os.replace',side_effect=OSError('disk error')):
                with self.assertRaises(OSError): save(controller,path)
            self.assertEqual(path.read_bytes(),before)
            self.assertEqual(list(Path(directory).iterdir()),[path])

    def test_invalid_version_fields_types_and_turn_rejected(self):
        _, controller = self.fixture()
        for change in ('version','extra','type','turn','rng'):
            data = json.loads(dumps(controller))
            snapshot = data['snapshot']['fields']
            if change == 'version': data['version'] = 99
            elif change == 'extra': snapshot['unexpected'] = 1
            elif change == 'type': snapshot['game']['type'] = 'os.system'
            elif change == 'turn': snapshot['human_turn']['fields']['turn'] = -1
            else: snapshot['random_state'] = [3,[1],None]
            with self.assertRaises(ValueError): loads(json.dumps(data).encode())
        with self.assertRaises(ValueError): loads(b'{"version":1,"version":2}')
        controller.end_human_turn(turn=controller.game.turn)
        with self.assertRaises(ValueError): dumps(controller)

    def test_version_three_rules_fill_defaults_and_preserve_old_railroad_bonus(self):
        _, controller = self.fixture()
        data = json.loads(dumps(controller))
        catalog = data['snapshot']['fields']['game']['fields']['scenario']['fields']['rules']['fields']
        del catalog['global_rules'][0]['fields']['healing_rates']
        del catalog['technologies'][0]['fields']['media_key']
        terrain = catalog['terrains'][0]['fields']
        del terrain['improvement_yields']
        terrain['railroad_bonus'] = 7

        with self.assertRaises(ValueError):
            loads(json.dumps(data).encode())
        data['version'] = 3
        rules = loads(json.dumps(data).encode()).game.scenario.rules
        self.assertEqual(rules.global_rules[0].healing_rates.city, 2)
        self.assertEqual(rules.technologies[0].media_key, '')
        self.assertIsNotNone(rules.terrains[0].improvement_yields)
        self.assertEqual(rules.terrains[0].improvement_yields.railroad.commerce, 7)

    def test_version_four_defaults_new_calendar_fields(self):
        _, controller = self.fixture()
        data = json.loads(dumps(controller))
        data['version'] = 4
        options = data['snapshot']['fields']['game']['fields']['scenario']['fields']['options']['fields']
        for key in ('start_day', 'start_hour', 'negative_label', 'positive_label'):
            del options[key]
        self.assertEqual(loads(json.dumps(data).encode()).game.scenario.options, controller.game.scenario.options)

    def test_version_twenty_defaults_worker_configuration(self):
        game, controller = self.fixture()
        job = WorkerJob('Road', '', 6, -1, (), 'BuildRoad')
        game.scenario.rules = replace(game.scenario.rules, worker_jobs=(job,))
        data = json.loads(dumps(controller))
        data['version'] = 20
        rules = data['snapshot']['fields']['game']['fields']['scenario']['fields']['rules']['fields']
        worker = rules['worker_jobs'][0]['fields']
        for key in ('ai_score', 'validators', 'effects', 'improvement'):
            del worker[key]
        restored = loads(json.dumps(data).encode())
        self.assertEqual(restored.game.scenario.rules.worker_jobs, (job,))

    def test_version_twenty_five_preserves_inferred_walls(self):
        game, controller = self.fixture()
        _, _, building = test_production_eligibility.BuildingEligibilityTests().fixture()
        building = replace(building, bombard_defense=8)
        game.scenario.rules = replace(game.scenario.rules, buildings=(building,))
        snapshot = json.loads(dumps(controller))
        snapshot['version'] = 25
        rules = snapshot['snapshot']['fields']['game']['fields']['scenario']['fields']['rules']['fields']
        del rules['buildings'][0]['fields']['provides_walls']
        del rules['buildings'][0]['fields']['population_cost']
        restored = loads(json.dumps(snapshot).encode()).game.scenario.rules.buildings[0]
        self.assertTrue(restored.is_wall)
        self.assertTrue(restored.towns_only)
        self.assertEqual(restored.population_cost, 0)

    def test_codec_preserves_binary_and_rejects_invalid_shapes(self):
        source = {'record': [memoryview(b'\x00\xff')], 'empty': []}
        self.assertEqual(decode(encode(source),dict[str,list[memoryview]]),source)
        for value, kind in ((True,int),([1],tuple[int,int]),([1,1],set[int]),
                            ([[1,2],[1,3]],dict[int,int]),(float('nan'),float)):
            with self.assertRaises(ValueError): decode(value,kind)

    @unittest.skipUnless(os.environ.get('OPENCIV3_TEST_MEDIA'),'Civ III media not configured')
    def test_real_scenario_snapshot_embeds_rules_without_reopening_sources(self):
        root = Path(os.environ['OPENCIV3_TEST_MEDIA'])/'Conquests'
        definition = ScenarioDefinition.load(root/'Scenarios/2 MP Rise of Rome.biq',root/'conquests.biq')
        definition.select('Rome','Monarch')
        game = GameState.from_scenario(definition)
        controller = TurnController(game,Random(74))
        controller.advance()
        unit = next(unit for unit in game.units if unit.owner == game.human_player)
        unit.goto_destination = (unit.x,unit.y)
        raw = dumps(controller)
        with patch.object(ScenarioDefinition,'load',side_effect=AssertionError('Source was reopened')):
            restored = loads(raw)
        self.assertEqual(restored.game,game)
        restored.game.validate()
        self.assertEqual(restored.game.units[game.units.index(unit)].goto_destination,unit.goto_destination)

    @unittest.skipUnless(os.environ.get('OPENCIV3_TEST_MEDIA'), 'Civ III media not configured')
    def test_pre_v35_authored_map_save_recovers_high_biq_flags(self):
        root = Path(os.environ['OPENCIV3_TEST_MEDIA']) / 'Conquests'
        definition = ScenarioDefinition.load(root / 'Conquests/Intro3 New Alliances.biq', root / 'conquests.biq')
        definition.select(definition.playable[0].name, definition.difficulties[0].name)
        game = GameState.from_scenario(definition)
        controller = TurnController(game, Random(0))
        self.assertIsInstance(controller.advance(), HumanTurn)
        original_flags = game.scenario.options.victory_flags
        self.assertTrue(original_flags & REGICIDE)
        chosen_low_flags = 8
        game.scenario.options = replace(game.scenario.options, victory_flags=chosen_low_flags)
        snapshot = json.loads(dumps(controller))
        snapshot['version'] = 34
        fields = snapshot['snapshot']['fields']['game']['fields']
        for player in fields['players']:
            player['fields'].pop('cities_lost')
            player['fields'].pop('victory_points')
            player['fields'].pop('golden_age_turns')

        restored = loads(json.dumps(snapshot).encode()).game
        self.assertEqual(restored.scenario.options.victory_flags & 255, chosen_low_flags)
        self.assertTrue(restored.scenario.options.victory_flags & REGICIDE)
        self.assertTrue(all(player.cities_lost == player.victory_points == 0 for player in restored.players))
        self.assertTrue(all(player.golden_age_turns is None for player in restored.players))
