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
from openciv3.cities import CityBuilding
from openciv3.city_production import create_city_unit
from openciv3.game_state import GameState
from openciv3.inflows import Inflow, WealthRule
from openciv3.hydrology import river_edges
from openciv3.legacy_json_save import decode_legacy_world, repair_legacy_building_icons
from openciv3.media import MediaCatalog
from openciv3.pathfinding import UnitPath
from openciv3.player_economy import unit_support
from openciv3.production_cost import city_building_cost, city_unit_cost
from openciv3.production_eligibility import can_build
from openciv3.research import remaining_research_cost
from openciv3.rules import WorkerJob
from openciv3.save_codec import decode, encode
from openciv3.savegame import dumps, loads, save, load
from openciv3.scenario_model import REGICIDE, ScenarioDefinition
from openciv3.settings import Settings
from openciv3.standalone import load_ruleset
from openciv3.treasury import settle_treasury
from openciv3.turn_controller import TurnController, HumanTurn
from openciv3.unit_missions import SettlerMission
from openciv3.world import Overlay
import test_turn_controller
import test_production_eligibility


class SaveGameTests(unittest.TestCase):
    def fixture(self):
        game, controller = test_turn_controller.TurnControllerTests().fixture()
        self.assertIsInstance(controller.advance(), HumanTurn)
        return game, controller

    def test_legacy_save_preserves_explicit_crossings_and_camps(self):
        project = Path(__file__).resolve().parents[1] / 'C7'
        root = load_ruleset(project)
        features = (['riverNorth', 'riverNortheast', 'barbarianCamp'], ['riverWest', 'riverSoutheast'],
                    ['riverEast', 'riverSouthwest'], ['riverSouth', 'riverNorthwest'])
        root['map'] = {
            'tilesWide': 4, 'tilesTall': 2,
            'tiles': [
                {'id': f'tile-{index}', 'x': x, 'y': y, 'baseTerrain': 'grassland', 'features': directions,
                 'overlays': ['road'] if index == 0 else []}
                for index, ((x, y), directions) in enumerate(zip(((0, 0), (2, 0), (1, 1), (3, 1)), features))
            ],
        }
        world = decode_legacy_world(root, Path('legacy.json')).definition.world
        assert world is not None
        self.assertEqual([river_edges(world, tile) for tile in world.tiles], [0x03, 0x48, 0x24, 0x90])
        self.assertEqual([tile.overlays for tile in world.tiles],
                         [Overlay.ROAD | Overlay.BARBARIAN_CAMP, Overlay(0), Overlay(0), Overlay(0)])

    @unittest.skipUnless(os.environ.get('OPENCIV3_TEST_MEDIA'), 'Civ III media not configured')
    def test_repairs_missing_legacy_scenario_icon_rows_from_its_catalog(self):
        root = Path(os.environ['OPENCIV3_TEST_MEDIA'])
        conquests = root / 'Conquests'
        scenario = ScenarioDefinition.load(conquests / 'Conquests/8 Napoleonic Europe.biq', conquests / 'conquests.biq')
        scenario.select('France', 'Monarch')
        game = GameState.from_scenario(scenario)
        saved_rows = {'BLDG_Palace': 0, 'BLDG_Library': 0, 'BLDG_Naval_Academy': -1, 'BLDG_Harbor': 25}
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, buildings=tuple(
            replace(building, icon_row=saved_rows.get(building.civilopedia_entry, -1))
            for building in rules.buildings if not building.is_wealth_placeholder))
        with TemporaryDirectory() as directory:
            settings = Settings(Path(directory) / 'C7.ini')
            settings.set('locations', 'civ3InstallDir', str(root.resolve()))
            media = MediaCatalog(Path(__file__).resolve().parents[1] / 'C7', settings)
            repair_legacy_building_icons(game, media)
        restored = {building.civilopedia_entry: building.icon_row for building in game.scenario.rules.buildings}
        self.assertEqual(restored['BLDG_Palace'], 0)
        self.assertEqual(restored['BLDG_Library'], 5)
        self.assertEqual(restored['BLDG_Naval_Academy'], 57)
        self.assertEqual(restored['BLDG_Harbor'], 25)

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

    def test_settler_routes_round_trip_and_version_39_restores_the_destination(self):
        game, controller = self.fixture()
        unit = create_city_unit(game, game.cities[0], 0)
        destination = (unit.x + 4, unit.y)
        mission = SettlerMission('build_city', destination, remaining_steps=((unit.x + 2, unit.y), destination))
        unit.settler_mission = mission
        data = dumps(controller)
        self.assertEqual(loads(data).game.units[0].settler_mission, mission)

        snapshot = json.loads(data)
        snapshot['version'] = 39
        fields = snapshot['snapshot']['fields']['game']['fields']['units'][0]['fields']
        del fields['settler_mission']['fields']['remaining_steps']
        legacy = loads(json.dumps(snapshot).encode()).game.units[0].settler_mission
        self.assertEqual(legacy, replace(mission, remaining_steps=()))

    def test_repairs_a_saved_wealth_building_without_shifting_biq_indices(self):
        game, controller = self.fixture()
        city = next(city for city in game.cities if city.owner == game.human_player)
        _, _, template = test_production_eligibility.BuildingEligibilityTests().fixture()
        marker = replace(template, name='Благосостояние', civilopedia_entry='BLDG_Wealth', cost=0, culture=0)
        rules = game.scenario.rules
        index = len(rules.buildings)
        game.scenario.rules = replace(rules, buildings=(*rules.buildings, marker),
                                      global_rules=(replace(rules.global_rules[0], wealth=WealthRule.COMMERCE),))
        self.assertFalse(can_build(game, city, index))
        city.select_building(index)
        city.buildings.append(CityBuilding(index, city.owner))
        city.shields_stored = 4

        restored = loads(dumps(controller)).game
        loaded_city = next(other for other in restored.cities if other.id == city.id)
        self.assertEqual(restored.scenario.rules.buildings[index], marker)
        self.assertIs(loaded_city.producing_inflow, Inflow.WEALTH)
        self.assertIsNone(loaded_city.producing_building)
        self.assertEqual(loaded_city.buildings, city.buildings[:-1])
        self.assertEqual(loaded_city.shields_stored, city.shields_stored)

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

    @unittest.skipUnless(os.environ.get('OPENCIV3_TEST_MEDIA'), 'Civ III media not configured')
    def test_version_37_biq_catalog_recovers_orders_and_wonders_by_index(self):
        from openciv3.building_rules import BuildingEffect
        from openciv3.cities import CityBuilding
        from openciv3.rules import RuleCatalog
        from openciv3.unit_rules import UnitOrder

        root = Path(os.environ['OPENCIV3_TEST_MEDIA']) / 'Conquests'
        definition = ScenarioDefinition.load(root / 'Scenarios/2 MP Rise of Rome.biq', root / 'conquests.biq')
        base_rules = RuleCatalog.from_scenarios(definition.defaults, definition.defaults)
        by_entry = {unit.civilopedia_entry: unit for unit in base_rules.units}
        self.assertTrue(by_entry['PRTO_Settler'].orders & UnitOrder.BUILD_CITY)
        self.assertFalse(by_entry['PRTO_Settler'].orders & UnitOrder.BUILD_ROAD)
        self.assertTrue(by_entry['PRTO_Worker'].orders & UnitOrder.BUILD_ROAD)
        self.assertFalse(by_entry['PRTO_Worker'].orders & UnitOrder.BUILD_CITY)
        base_buildings = {building.civilopedia_entry: building for building in base_rules.buildings}
        for entry in ('BLDG_Pyramids', 'BLDG_Great_Library', 'BLDG_Great_Wall'):
            self.assertTrue(base_buildings[entry].effects & BuildingEffect.WONDER, entry)

        definition.select('Rome', 'Monarch')
        game = GameState.from_scenario(definition)
        controller = TurnController(game, Random(0))
        self.assertIsInstance(controller.advance(), HumanTurn)

        units, buildings = game.scenario.rules.units, game.scenario.rules.buildings
        settler = next(i for i, unit in enumerate(units) if unit.civilopedia_entry == 'PRTO_Settler')
        worker = next(i for i, unit in enumerate(units) if unit.civilopedia_entry == 'PRTO_Worker')
        wonder = next(i for i, item in enumerate(buildings) if item.civilopedia_entry == 'BLDG_Great_Library')
        self.assertTrue(units[settler].orders & UnitOrder.BUILD_CITY)
        self.assertTrue(units[worker].orders & UnitOrder.BUILD_ROAD)
        self.assertTrue(buildings[wonder].effects & BuildingEffect.WONDER)
        city = game.cities[0]
        if all(item.building != wonder for item in city.buildings):
            city.buildings.append(CityBuilding(wonder, city.owner))
        game.great_wonders_built.discard(wonder)
        game.great_wonders_built.add(len(buildings) - 1)

        for historical_towns_bit in (0, 1 << 128):
            with self.subTest(historical_towns_bit=historical_towns_bit):
                saved = json.loads(dumps(controller))
                saved['version'] = 37
                rules = saved['snapshot']['fields']['game']['fields']['scenario']['fields']['rules']['fields']
                for section, group, mask, offset, width, indices in (
                    ('PRTO', 'units', 'orders', 168, 20, (settler, worker)),
                    ('BLDG', 'buildings', 'effects', 236, 16, (wonder,)),
                ):
                    source = definition.scenario if section in definition.scenario.sections else definition.defaults
                    for index in indices:
                        value = int.from_bytes(source.sections[section][index][offset:offset + width], 'little')
                        rules[group][index]['fields'][mask] = value | (historical_towns_bit if section == 'BLDG' else 0)

                restored = loads(json.dumps(saved).encode()).game
                self.assertEqual(restored.scenario.rules.units[settler].orders, units[settler].orders)
                self.assertEqual(restored.scenario.rules.units[worker].orders, units[worker].orders)
                expected = int(buildings[wonder].effects)
                if historical_towns_bit:
                    expected |= int(BuildingEffect.TOWNS_ONLY)
                self.assertEqual(int(restored.scenario.rules.buildings[wonder].effects), expected)
                self.assertIn(wonder, restored.great_wonders_built)
                self.assertIn(len(buildings) - 1, restored.great_wonders_built)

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
        self.assertTrue(game.world.biq_river_crossings)
        previous = json.loads(raw)
        previous['version'] = 38
        saved = previous['snapshot']['fields']['game']['fields']
        for source in (saved, saved['scenario']['fields']):
            del source['world']['fields']['biq_river_crossings']
        with patch.object(ScenarioDefinition,'load',side_effect=AssertionError('Source was reopened')):
            restored = loads(raw)
            upgraded = loads(json.dumps(previous).encode())
        self.assertEqual(restored.game,game)
        self.assertEqual(upgraded.game, game)
        restored.game.validate()
        self.assertEqual(restored.game.units[game.units.index(unit)].goto_destination,unit.goto_destination)

    @unittest.skipUnless(os.environ.get('OPENCIV3_TEST_MEDIA'), 'Civ III media not configured')
    def test_observer_applies_monarch_ai_modifiers_without_changing_the_save(self):
        root = Path(os.environ['OPENCIV3_TEST_MEDIA']) / 'Conquests'
        definition = ScenarioDefinition.load(root / 'Scenarios/2 MP Rise of Rome.biq', root / 'conquests.biq')
        definition.select('Rome', 'Monarch')
        controller = TurnController(GameState.from_scenario(definition), Random(74))
        self.assertIsInstance(controller.advance(), HumanTurn)
        manual_save = dumps(controller)
        controller.game.observer_mode = True
        observed_save = dumps(controller)
        self.assertEqual(observed_save, manual_save)

        # The C# city slider rounds each science and luxury allocation down.
        for observing, expected in ((False, (30, 300, 19, 672, 14)), (True, (27, 270, 6, 746, 27))):
            with self.subTest(observing=observing):
                replay = loads(observed_save)
                game = replay.game
                player = game.players[game.human_player]
                self.assertTrue(game.is_human_controlled(player))
                game.observer_mode = observing
                self.assertTrue(player.human)
                capital = next(city for city in game.cities if city.owner == game.human_player and city.capital)
                rules = game.scenario.rules
                settler = next(unit for unit in rules.units if unit.name == 'Settler')
                palace = next(building for building in rules.buildings if building.name == 'Palace')
                literature = next(i for i, tech in enumerate(rules.technologies) if tech.name == 'Literature')
                actual = (city_unit_cost(game, capital, settler), city_building_cost(game, capital, palace),
                          unit_support(game, player).cost, remaining_research_cost(game, player, literature),
                          settle_treasury(game, player, rng=replay.rng).net_gold)
                self.assertEqual(actual, expected)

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
