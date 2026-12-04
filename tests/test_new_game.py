from dataclasses import replace
import os
from pathlib import Path
from random import Random
import struct
import unittest
from unittest.mock import patch

from civ3_console.native_api import create_world_game
from openciv3.city_founding import can_found_city, found_city
from openciv3.game_state import GameState
from openciv3.new_game import PlayerSelection, initialize_generated_game, select_civilizations
from openciv3.scenario_model import ScenarioDefinition
from openciv3.turn_controller import HumanTurn, RoundAdvanced, TurnController
from civ3_ai.civilization_ai import AITradePause
from openciv3.savegame import dumps, loads
from openciv3.world_biomes import Temperature
from openciv3.world_elevation import WorldAge
from openciv3.world_generation import WorldSettings, generate_world
from openciv3.world_shape import Landform
from openciv3.world_size import WorldSize
from openciv3.world_vegetation import Climate


@unittest.skipUnless(os.environ.get('OPENCIV3_TEST_MEDIA'),'Requires Conquests rules')
class NewGameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path=Path(os.environ['OPENCIV3_TEST_MEDIA'])/'Conquests/conquests.biq'
        cls.definition=ScenarioDefinition.load(path,path)
        cls.settings=WorldSettings(WorldSize(16,100,'Setup test',60,8,4,80),42,
                                   landform=Landform.CONTINENTS,max_shape_attempts=1)
        cls.generated=generate_world(cls.settings,cls.definition.rules)
        cls.human=next(c for c in cls.definition.playable if 'Expansionist' in c.traits)
        cls.selection=PlayerSelection(cls.human.name,cls.definition.difficulties[2].name,('Random','Random','NONE'))

    def make_game(self):
        return initialize_generated_game(self.definition,self.settings,self.generated,self.selection)

    def test_classic_pacing_has_its_own_calendar_and_saved_research_limits(self):
        source = self.definition
        authored = replace(source.options, start_year=-9000, time_unit=1, start_month=5,
                           time_scale=((100, 999),), turn_limit=650)
        custom = replace(source.rules.global_rules[0], minimum_research_time=1, maximum_research_time=1000)
        definition = replace(source, options=authored, rules=replace(source.rules, global_rules=(custom,)))
        with (patch('civ3_console.native_api.world_sizes', return_value=[self.settings.size]),
              patch('openciv3.new_game.generate_world', return_value=self.generated)):
            args = (definition, self.selection.civilization, self.selection.difficulty,
                    0, self.settings.seed, 1, 60, 4, 1, 1, 1, list(self.selection.opponents), True, True)
            classic = create_world_game(*args, classic_pacing=True)
            installed = create_world_game(*args)

        self.assertEqual(installed.scenario.options.calendar.display(0), 'May, 9000 BC')
        self.assertEqual(installed.scenario.rules.global_rules[0].maximum_research_time, 1000)
        self.assertEqual(classic.year, -4000)
        self.assertEqual(classic.scenario.options.calendar.display(280), '1450 AD')
        self.assertEqual(classic.scenario.options.calendar.display(415), '1900 AD')
        self.assertEqual(classic.scenario.options.turn_limit, 540)
        controller = TurnController(classic, Random(classic.seed))
        controller.advance()
        restored = loads(dumps(controller)).game
        research = restored.scenario.rules.global_rules[0]
        self.assertEqual((research.minimum_research_time, research.maximum_research_time), (4, 50))
        self.assertEqual(restored.scenario.options.calendar, classic.scenario.options.calendar)
        self.assertEqual(definition.options, authored)
        self.assertEqual(definition.rules.global_rules, (custom,))

    def test_opponents_are_unique_deterministic_and_invalid_capacity_rejected(self):
        selection=replace(self.selection,opponents=(self.human.name,'unknown','NONE'))
        ids=select_civilizations(self.definition,selection,42)
        self.assertEqual(ids,select_civilizations(self.definition,selection,42))
        self.assertEqual(ids[0],self.human.index)
        self.assertEqual(len(set(ids)),3)
        with self.assertRaises(ValueError):
            select_civilizations(self.definition,replace(selection,opponents=('Random',)*len(self.definition.civilizations)),42)
        with self.assertRaises(ValueError):
            select_civilizations(self.definition,replace(selection,civilization='missing'),42)
        with self.assertRaises(ValueError):
            select_civilizations(self.definition,replace(selection,difficulty='missing'),42)

    def test_players_units_visibility_and_draft_isolation(self):
        original_sections=dict(self.definition.scenario.sections)
        game=self.make_game()
        selected=select_civilizations(self.definition,self.selection,42)
        self.assertEqual({p.civilization for p in game.players if p.included}, {0,*selected})
        self.assertEqual(game.human_player,self.human.index)
        self.assertEqual(game.seed,42)
        self.assertEqual(game.barbarian_activity,1)
        self.assertEqual(game.scenario.world_size,self.settings.size)
        self.assertFalse(game.cities)
        self.assertEqual(len(game.world.starts),3)
        limits=game.scenario.rules.global_rules[0]
        for player in game.players:
            if not player.included or player.barbarian: continue
            civ=game.scenario.civilizations[player.civilization]
            units=[u for u in game.units if u.owner==player.civilization]
            expected=[limits.start_unit_type1,limits.start_unit_type2]
            if 'Expansionist' in civ.traits: expected.append(limits.scout)
            self.assertEqual([u.prototype for u in units],expected)
            self.assertEqual(player.gold,10)
            self.assertEqual(player.known_technologies,set(civ.starting_techs))
            self.assertEqual(len({(u.x,u.y) for u in units}),1)
            for unit in units:
                proto=game.scenario.rules.units[unit.prototype]
                self.assertEqual(unit.hit_points,game.scenario.rules.experience_levels[1].base_hit_points+proto.hp_bonus)
                self.assertEqual(unit.movement_remaining,proto.movement)
                self.assertEqual((unit.previous_x,unit.previous_y),(-1,-1))
                self.assertIn((unit.x,unit.y),game.visibility[player.civilization].visible)
        game.validate()
        self.assertIsNone(self.definition.world)
        self.assertEqual(self.definition.scenario.sections,original_sections)
        self.assertEqual(self.definition.selected_civilization,'')

    def test_found_city_play_round_and_save_generated_game(self):
        game=self.make_game()
        controller=TurnController(game,Random(42))
        event=controller.advance()
        self.assertIsInstance(event,HumanTurn)
        settler=next(u for u in game.units if u.owner==game.human_player and can_found_city(game,u))
        city=found_city(game,settler,'First City',rng=controller.rng)
        self.assertEqual(city.owner,game.human_player)
        controller.end_human_turn(turn=event.turn)
        for _ in range(30):
            event=controller.advance()
            if isinstance(event,AITradePause): controller.respond_to_trade(accept=False)
            if isinstance(event,RoundAdvanced): break
        else: self.fail('Generated game never completed its first round')
        self.assertEqual(game.turn,1)
        self.assertIsInstance(controller.advance(),HumanTurn)
        restored=loads(dumps(controller))
        self.assertEqual(restored.game,game)
        restored.game.validate()

    def test_shortfall_and_excess_slots_fail_without_mutating_draft(self):
        bad=replace(self.generated,world=replace(self.generated.world,starts=()))
        with self.assertRaises(ValueError): initialize_generated_game(self.definition,self.settings,bad,self.selection)
        with self.assertRaises(ValueError): initialize_generated_game(self.definition,self.settings,self.generated,replace(self.selection,opponents=('Random',)*4))
        self.assertIsNone(self.definition.world)

    def test_rules_only_biq_passes_world_characteristics_to_generator(self):
        raw = bytearray(56)
        for offset, value in ((0, 52), (4, 3), (8, 2), (12, 4), (16, -1), (20, 3), (24, 0),
                              (28, 3), (32, 2), (36, 3), (40, 0), (44, 3), (48, 2), (52, 0)):
            struct.pack_into('<i', raw, offset, value)
        rules = self.definition
        scenario = replace(rules.scenario, sections={**rules.scenario.sections,
                           'TILE': [], 'WCHR': [memoryview(raw)]})
        definition = ScenarioDefinition.from_scenarios(rules.source, scenario, rules.defaults, seed=42)
        self.assertIsNone(definition.world)
        self.assertIsNotNone(definition.world_size)
        definition.select(self.selection.civilization, self.selection.difficulty)
        definition.options = replace(definition.options, allowed_civilizations=(self.human.index,))
        with patch('openciv3.new_game.generate_world', return_value=self.generated) as generate:
            game = GameState.from_scenario(definition)
        settings = generate.call_args.args[0]
        self.assertEqual(settings, WorldSettings(replace(definition.world_size, civilization_count=1), 42,
                         landform=Landform.ARCHIPELAGO, ocean_percent=60, climate=Climate.WET,
                         temperature=Temperature.COOL, age=WorldAge.FIVE_BILLION, barbarian_activity=-1))
        self.assertEqual(game.barbarian_activity, -1)
        self.assertEqual(game.scenario.assigned_civilizations, (self.human.index,))
        self.assertEqual(len(game.world.starts), 1)
        limits = game.scenario.rules.global_rules[0]
        self.assertEqual([unit.prototype for unit in game.units],
                         [limits.start_unit_type1, limits.start_unit_type2, limits.scout])
