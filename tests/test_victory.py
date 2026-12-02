from dataclasses import replace
from random import Random
import struct
import unittest

from openciv3.victory import check_victory,victory_statuses,VictoryKind as V,VictoryResult
from openciv3.history import HistoryRecord,record_player_history
from openciv3.cities import CityBuilding
from openciv3.building_rules import BuildingEffect
from openciv3.city_production import advance_building_production
from openciv3.scenario_model import VICTORY_POINT_SCORING, WONDER_VICTORY
from openciv3.savegame import dumps, loads
from openciv3.turn_controller import TurnController,RoundAdvanced,HumanTurn
import test_cities
import test_scenarios
import test_turn_phases


class VictoryTests(unittest.TestCase):
    def fixture(self):
        game,city=test_turn_phases.TurnPhaseTests().fixture()
        game.scenario.options=replace(game.scenario.options,victory_flags=0,turn_limit=100)
        for player in game.players:
            player.included=player.barbarian or player.civilization==city.owner
        return game,city

    def test_conquest_flag_and_excluded_rivals(self):
        game,city=self.fixture()
        self.assertIsNone(check_victory(game))
        game.scenario.options=replace(game.scenario.options,victory_flags=8)
        result=check_victory(game)
        self.assertEqual((result.owner,result.kind),(city.owner,V.CONQUEST))
        self.assertTrue(game.game_over)
        self.assertEqual(game.winner,result)
        self.assertIsNone(check_victory(game))
        self.assertIsNone(record_player_history(game,city.owner))

    def test_save_validation_checks_recorded_winner(self):
        game, city = self.fixture()
        game.game_over = True
        game.winner = VictoryResult(city.owner, None, None)
        game.validate()
        game.winner = VictoryResult(len(game.players), None, None)
        with self.assertRaisesRegex(ValueError, 'victory'):
            game.validate()

    def test_living_rival_prevents_conquest(self):
        game,city=self.fixture()
        game.scenario.options=replace(game.scenario.options,victory_flags=8)
        game.players[1].included=True
        self.assertIsNone(check_victory(game))
        game.players[1].defeated=True
        self.assertEqual(check_victory(game).kind,V.CONQUEST)

    def test_domination_threshold_and_precedence(self):
        game,city=self.fixture()
        game.scenario.options=replace(game.scenario.options,victory_flags=9)
        tiles=game.world.tiles
        game.world=replace(game.world,tiles=tuple(replace(tile,base_terrain=0) for tile in tiles))
        size=len(tiles)
        count=(66*size+99)//100
        game.ownership={(tile.x,tile.y):city.id for tile in tiles[:count]}
        game.visibility[city.owner].known={(tile.x,tile.y) for tile in tiles}
        status=victory_statuses(game)[0]
        self.assertEqual(status.area_percent,66)
        self.assertEqual(status.population_percent,100)
        self.assertEqual(check_victory(game).kind,V.DOMINATION)

    def test_empty_population_and_ocean_world_do_not_dominate(self):
        game,city=self.fixture()
        game.scenario.options=replace(game.scenario.options,victory_flags=1)
        game.world=replace(game.world,tiles=tuple(replace(tile,base_terrain=13) for tile in game.world.tiles))
        city.residents.clear()
        status=victory_statuses(game)[0]
        self.assertIsNone(status.area_percent)
        self.assertIsNone(status.population_percent)
        self.assertIsNone(check_victory(game))

    def test_human_spaceship_launch_is_explicit_and_survives_a_save(self):
        game, city = self.fixture()
        rules = game.scenario.rules
        parts = replace(rules.global_rules[0], spaceship_parts=(2,))
        building = replace(test_cities.CityInitializationTests().definition().rules.buildings[0], spaceship_part=0)
        game.scenario.rules = replace(rules, global_rules=(parts,), buildings=(building, *rules.buildings[1:]))
        game.scenario.options = replace(game.scenario.options, victory_flags=2)
        city.capital = True
        city.buildings = [CityBuilding(0, city.owner)]
        controller = TurnController(game, Random(0))
        controller.advance()
        with self.assertRaisesRegex(ValueError, 'cannot launch'):
            controller.launch_human_spaceship(turn=game.turn)

        city.buildings.append(CityBuilding(0, city.owner))
        self.assertIsNone(check_victory(game))
        with self.assertRaisesRegex(ValueError, 'during your turn'):
            controller.launch_human_spaceship(turn=game.turn + 1)
        result = controller.launch_human_spaceship(turn=game.turn)
        self.assertEqual(result, VictoryResult(city.owner, V.SPACE_RACE, game.turn))
        self.assertEqual(loads(dumps(controller)).game.winner, result)
        with self.assertRaisesRegex(ValueError, 'cannot launch'):
            controller.launch_human_spaceship(turn=game.turn)

    def test_completed_ai_spaceship_launches_at_victory_checkpoint(self):
        game, city = self.fixture()
        rival = game.players[1]
        rival.included = True
        rules = game.scenario.rules
        part = replace(test_cities.CityInitializationTests().definition().rules.buildings[0], spaceship_part=0)
        game.scenario.rules = replace(rules, buildings=(part, *rules.buildings[1:]),
                                      global_rules=(replace(rules.global_rules[0], spaceship_parts=(1,)),))
        game.scenario.options = replace(game.scenario.options, victory_flags=2)
        game.cities.append(replace(city, id=city.id + 1, owner=1, capital=True,
                                   buildings=[CityBuilding(0, 1)]))

        self.assertEqual(check_victory(game), VictoryResult(1, V.SPACE_RACE, game.turn))

    def test_scenario_single_city_cultural_victory_uses_only_owner_culture(self):
        game, city = self.fixture()
        ids = (city.owner, 1)
        raw = bytearray(test_scenarios.game(ids))
        struct.pack_into('<ii', raw, 5328 + 8 * len(ids), 200, 1000)
        game.scenario.scenario.sections['GAME'] = [memoryview(raw)]
        self.assertEqual(game.scenario.cultural_limits, (200, 1000))
        city.culture[city.owner] = 199
        city.culture[1] = 500
        game.scenario.options = replace(game.scenario.options, victory_flags=16)
        self.assertIsNone(check_victory(game))

        city.culture[city.owner] = 200
        self.assertEqual(check_victory(game), VictoryResult(city.owner, V.CULTURAL, game.turn))

    def test_empire_cultural_victory_requires_twice_the_strongest_rival(self):
        game, city = self.fixture()
        ids = (city.owner, 1)
        raw = bytearray(test_scenarios.game(ids))
        struct.pack_into('<ii', raw, 5328 + 8 * len(ids), 10_000, 1000)
        game.scenario.scenario.sections['GAME'] = [memoryview(raw)]
        game.players[1].included = True
        rival = replace(city, id=city.id + 1, owner=1, culture={1: 501})
        game.cities.append(rival)
        city.culture[city.owner] = 1000
        game.scenario.options = replace(game.scenario.options, victory_flags=16)
        self.assertIsNone(check_victory(game))

        rival.culture[1] = 500
        self.assertEqual(check_victory(game), VictoryResult(city.owner, V.CULTURAL, game.turn))

    def test_coalition_conquest_treats_surviving_allies_as_one_side(self):
        from openciv3.victory_report import victory_report

        game, city = self.fixture()
        ally = next(player for player in game.players if not player.barbarian and player.civilization != city.owner)
        ally.included = True
        game.diplomacy.membership = {city.owner: 1, ally.civilization: 1}
        game.diplomacy.alliance_names = {1: 'The Coalition'}
        game.scenario.options = replace(game.scenario.options, victory_flags=8)
        self.assertIsNone(check_victory(game))

        game.scenario.options = replace(game.scenario.options, alliance_victory_type=1)
        game.history[city.owner] = [HistoryRecord(0, 100, 20, 0)]
        game.history[ally.civilization] = [HistoryRecord(0, 100, 30, 0)]
        status, = victory_statuses(game)
        self.assertEqual(set(status.members), {city.owner, ally.civilization})
        self.assertEqual((status.rivals_alive, status.score, status.population_percent), (0, 50, 100))
        result = check_victory(game)
        self.assertEqual(result.kind, V.CONQUEST)
        self.assertIn(result.owner, status.members)
        for member in status.members:
            report = victory_report(game, member)
            self.assertEqual(report.civilization, 'The Coalition')
            self.assertEqual(report.sections[0].rows[0][1], 'The Coalition')

    def test_wonder_completion_awards_points_and_ends_wonder_victory(self):
        game, city = self.fixture()
        rules = game.scenario.rules
        wonder = replace(test_cities.CityInitializationTests().definition().rules.buildings[0],
                         effects=BuildingEffect.WONDER, cost=20)
        game.scenario.rules = replace(rules, buildings=(wonder,))
        game.scenario.options = replace(game.scenario.options, victory_flags=WONDER_VICTORY | VICTORY_POINT_SCORING)
        game.scenario.scenario.sections.pop('GAME', None)
        game.scenario.defaults.sections.pop('GAME', None)
        city.select_building(0)
        city.shields_stored = 1000
        self.assertIsNone(check_victory(game))

        completed = advance_building_production(game, city, 0)
        self.assertIsNotNone(completed)
        self.assertEqual(game.players[city.owner].victory_points, 200)
        self.assertEqual(check_victory(game), VictoryResult(city.owner, V.WONDER, game.turn))

    def test_victory_points_override_normal_score_at_limit(self):
        game, city = self.fixture()
        game.players[1].included = True
        game.scenario.options = replace(game.scenario.options, victory_flags=VICTORY_POINT_SCORING)
        game.players[1].victory_points = 30
        game.history[city.owner] = [HistoryRecord(0, 100, 150, 0)]
        self.assertIsNone(check_victory(game))
        game.turn = game.scenario.options.turn_limit
        self.assertEqual(check_victory(game), VictoryResult(1, V.TIME_LIMIT, game.turn))

    def test_surviving_alliance_keeps_defeated_members_victory_points(self):
        game, city = self.fixture()
        ally = game.players[1]
        ally.included = True
        game.diplomacy.membership = {city.owner: 1, ally.civilization: 1}
        game.scenario.options = replace(game.scenario.options, victory_flags=VICTORY_POINT_SCORING,
                                        alliance_victory_type=1)
        rules = game.scenario.victory_point_rules
        assert rules is not None
        game.players[city.owner].victory_points = 1
        ally.victory_points = rules.limit - 1
        ally.defeated = True

        status, = victory_statuses(game)
        self.assertEqual(status.members, (city.owner,))
        self.assertEqual(status.victory_points, rules.limit)
        self.assertEqual(check_victory(game), VictoryResult(city.owner, V.VICTORY_POINTS, game.turn))

    def test_time_limit_uses_history_score_and_stable_ties(self):
        game,city=self.fixture()
        game.players[1].included=True
        game.turn=100
        game.history[city.owner]=[HistoryRecord(0,100,20,0)]
        game.history[1]=[HistoryRecord(0,100,21,0)]
        self.assertEqual(check_victory(game).owner,1)
        game.game_over=False
        game.history[city.owner]=[HistoryRecord(0,100,21,0)]
        self.assertEqual(check_victory(game).owner,1)
        self.assertEqual(game.winner.kind,V.TIME_LIMIT)

    def test_round_controller_reports_new_victory_after_history(self):
        game,city=self.fixture()
        game.scenario.options=replace(game.scenario.options,turn_limit=1)
        controller=TurnController(game,Random(0))
        self.assertIsInstance(controller.advance(),HumanTurn)
        controller.end_human_turn(turn=0)
        event=controller.advance()
        self.assertIsInstance(event,RoundAdvanced)
        self.assertEqual(event.victory.kind,V.TIME_LIMIT)
        self.assertEqual(len(game.history[city.owner]),1)
        self.assertIsInstance(controller.advance(),HumanTurn)
