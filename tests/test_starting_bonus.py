from dataclasses import replace
from random import Random
import unittest

from openciv3.starting_bonus import spawn_starting_bonus
from openciv3.turn_phases import advance_economic_round
from openciv3.inflows import Inflow
import test_turn_phases


class StartingBonusTests(unittest.TestCase):
    def fixture(self):
        game, city = test_turn_phases.TurnPhaseTests().fixture()
        game.turn = 1
        game.players[city.owner].human = False
        difficulty = replace(game.scenario.difficulties[game.difficulty],
            extra_start_unit_1=1, extra_start_unit_2=2, ai_defensive_units=1, ai_offensive_units=1)
        game.scenario.difficulties = tuple(difficulty for _ in game.scenario.difficulties)
        source = game.scenario.rules.units[0]
        game.scenario.rules = replace(game.scenario.rules,
            units=tuple(replace(source, name=str(i), attack=attack, defense=defense,
                available_to=(city.owner,), prerequisite=-1, required_resources=(), upgrade_to=-1)
                for i, (attack, defense) in enumerate(((1, 4), (5, 1), (2, 2)))),
            global_rules=(replace(game.scenario.rules.global_rules[0], start_unit_type1=2, start_unit_type2=0),))
        return game, city

    def test_counts_best_units_and_city_state_preserved(self):
        game, city = self.fixture()
        before = city.size, city.shields_stored, city.producing_unit
        units = spawn_starting_bonus(game, city.owner)
        self.assertEqual([u.prototype for u in units], [2, 0, 0, 0, 1])
        self.assertEqual(len({u.id for u in game.units}), len(game.units))
        self.assertTrue(all((u.owner, u.x, u.y) == (city.owner, city.x, city.y) for u in units))
        self.assertEqual((city.size, city.shields_stored, city.producing_unit), before)

    def test_only_first_round_single_city_ai(self):
        for turn, human, count in ((0, False, 1), (2, False, 1), (1, True, 1), (1, False, 0), (1, False, 2)):
            with self.subTest(turn=turn, human=human, count=count):
                game, city = self.fixture()
                game.turn = turn
                game.players[city.owner].human = human
                game.cities = [city] * count
                self.assertEqual(spawn_starting_bonus(game, city.owner), ())
        game, city = self.fixture()
        self.assertEqual(spawn_starting_bonus(game, 0), ())

    def test_ineligible_strongest_unit_is_excluded(self):
        game, city = self.fixture()
        units = game.scenario.rules.units
        game.scenario.rules = replace(game.scenario.rules, units=units + (
            replace(units[0], attack=100, defense=100, prerequisite=999),))
        self.assertEqual([u.prototype for u in spawn_starting_bonus(game, city.owner)][-2:], [0, 1])

    def test_round_reports_bonus_units_once(self):
        game, city = self.fixture()
        game.turn = 0
        city.select_inflow(Inflow.WEALTH)
        for round_number in (1, 2):
            test_turn_phases.TurnPhaseTests().end_all(game)
            report = next(r for r in advance_economic_round(game, rng=Random(0)) if r.owner == city.owner)
            self.assertEqual(len(report.units_created), 5 if round_number == 1 else 0)
