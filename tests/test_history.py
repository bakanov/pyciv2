from dataclasses import replace
from random import Random
import unittest

from openciv3.history import HistoryRecord,turn_score,record_player_history
from openciv3.city_lifecycle import destroy_city
from openciv3.cities import CitizenMood
from openciv3.turn_phases import advance_economic_round
from openciv3.victory import check_victory
from openciv3.victory_report import victory_report
import test_turn_phases
import test_pathfinding


class HistoryTests(unittest.TestCase):
    def fixture(self):
        game,city=test_turn_phases.TurnPhaseTests().fixture()
        game.difficulty=0
        return game,city

    def test_known_owned_land_coast_sea_count_but_not_ocean(self):
        game,city=self.fixture()
        city.residents.clear()
        points=((10,10),(12,10),(14,10),(16,10),(18,10))
        game.ownership={point:city.id for point in points}
        game.visibility[city.owner].known=set(points[:-1])
        for point,terrain in zip(points,(0,11,12,13,0)):
            test_pathfinding.PathfindingTests().change(game,point,base_terrain=terrain)
        self.assertEqual(turn_score(game,city.owner),3)
        game.ownership[(14,10)]=999
        self.assertEqual(turn_score(game,city.owner),2)

    def test_population_weights_specialists_and_difficulty(self):
        game,city=self.fixture()
        game.ownership.clear()
        laborer=next(c for c in game.scenario.rules.citizens if c.default_citizen)
        game.scenario.rules=replace(game.scenario.rules,citizens=(laborer,replace(laborer,default_citizen=False)))
        for resident,mood in zip(city.residents,(CitizenMood.HAPPY,CitizenMood.CONTENT,CitizenMood.UNHAPPY)):
            resident.citizen_type=0
            resident.mood=mood
        city.residents.append(replace(city.residents[-1],citizen_type=1,tile_worked=None))
        self.assertEqual(turn_score(game,city.owner),4)
        game.difficulty=2
        self.assertEqual(turn_score(game,city.owner),12)

    def test_history_preserves_power_and_floors_running_average(self):
        game,city=self.fixture()
        game.ownership.clear()
        city.residents.clear()
        game.history[city.owner]=[HistoryRecord(-4000,71,9,0)]
        game.turn=1
        record=record_player_history(game,city.owner)
        self.assertEqual((record.power,record.score,record.victory_points),(71,4,0))
        self.assertEqual(record.date,game.scenario.options.calendar.raw(1))
        game.turn=2
        self.assertEqual(record_player_history(game,city.owner).score,2)

    def test_culture_uses_current_owner_and_record_is_snapshot(self):
        game,city=self.fixture()
        city.culture={city.owner:12,1:999}
        record=record_player_history(game,city.owner)
        self.assertEqual(record.culture,12)
        city.culture[city.owner]=18
        self.assertEqual(record.culture,12)

    def test_barbarians_and_finished_games_do_not_record(self):
        game,city=self.fixture()
        self.assertNotIn(0,game.history)
        self.assertIsNone(record_player_history(game,0))
        game.game_over=True
        self.assertIsNone(record_player_history(game,city.owner))
        self.assertEqual(game.history[city.owner],[])

    def test_economic_round_records_once_after_city_updates(self):
        game,city=self.fixture()
        for _ in range(2):
            test_turn_phases.TurnPhaseTests().end_all(game)
            advance_economic_round(game,rng=Random(0))
        self.assertEqual(len(game.history[city.owner]),2)
        self.assertEqual(game.history[city.owner][-1].culture,city.culture.get(city.owner,0))
        self.assertEqual(game.history[city.owner][-1].date,game.scenario.options.calendar.raw(2))
        self.assertNotIn(0,game.history)

    def test_defeated_player_score_updates_until_the_campaign_ends(self):
        game, city = self.fixture()
        owner = city.owner
        game.scenario.options = replace(game.scenario.options, victory_flags=0, turn_limit=1)
        game.history[owner] = [HistoryRecord(game.scenario.options.calendar.raw(0), 71, 20, 0)]
        destroy_city(game, city)
        self.assertTrue(game.players[owner].defeated)

        test_turn_phases.TurnPhaseTests().end_all(game)
        reports = advance_economic_round(game, rng=Random(0))
        self.assertNotIn(owner, {report.owner for report in reports})
        self.assertIsNotNone(check_victory(game))
        final = game.history[owner][-1]
        self.assertEqual((final.date, final.power, final.score), (game.scenario.options.calendar.raw(1), 71, 10))
        score = next(section for section in victory_report(game, owner).sections if section.title == 'Score')
        self.assertEqual(score.rows[-1][3], '10')

        test_turn_phases.TurnPhaseTests().end_all(game)
        advance_economic_round(game, rng=Random(0))
        self.assertEqual(len(game.history[owner]), 2)
        self.assertEqual(game.history[owner][-1], final)
