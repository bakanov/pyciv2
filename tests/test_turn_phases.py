from dataclasses import replace
from random import Random
import unittest

from openciv3.turn_phases import end_player_movement, advance_economic_round
from openciv3.player_economy import player_commerce
from openciv3.citizen_moods import recalculate_all_moods
from openciv3.inflows import Inflow
from openciv3.scenario_model import VICTORY_POINT_SCORING
from openciv3.victory import held_victory_locations
from openciv3.city_production import create_city_unit
from openciv3.unit_rules import UnitAbility, UnitDomain
from openciv3.worker_jobs import assign_worker_job
import test_city_production
import test_worker_jobs


class TurnPhaseTests(unittest.TestCase):
    def fixture(self):
        game,city = test_city_production.CityProductionTests().fixture()
        game.scenario.rules = replace(game.scenario.rules,global_rules=(
            replace(game.scenario.rules.global_rules[0],shields_cost_per_gold=8,turn_penalty_for_each_hurry_sacrifice=20),))
        for player in game.players:
            player.gold = 1000
            player.skip_first_turn = False
        return game,city

    def end_all(self,game):
        for player in game.players:
            if player.included and not player.defeated and not player.has_played_current_turn:
                end_player_movement(game,player.civilization,rng=Random(0))

    def test_requires_movement_completion_before_mutation(self):
        game,city = self.fixture()
        before = game.turn,game.year,game.players[game.human_player].gold
        with self.assertRaisesRegex(ValueError,'movement phases'):
            advance_economic_round(game,year=100,rng=Random(0))
        self.assertEqual((game.turn,game.year,game.players[game.human_player].gold),before)

    def test_victory_location_scores_once_for_a_stack_at_round_end(self):
        game, city = self.fixture()
        owner = city.owner
        game.scenario.options = replace(game.scenario.options, victory_flags=VICTORY_POINT_SCORING)
        game.scenario.scenario.sections.pop('GAME', None)
        game.scenario.defaults.sections.pop('GAME', None)
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, units=(replace(rules.units[0], defense=1),))
        point = city.x, city.y
        game.world = replace(game.world, tiles=tuple(replace(tile, victory_point=(tile.x, tile.y) == point)
                                                     for tile in game.world.tiles))
        game.scenario.world = game.world
        create_city_unit(game, city, 0)
        create_city_unit(game, city, 0)
        self.assertEqual(held_victory_locations(game), {point: owner})
        self.end_all(game)
        self.assertEqual(game.players[owner].victory_points, 0)

        advance_economic_round(game, rng=Random(0))
        self.assertEqual(game.players[owner].victory_points, 25)
        self.assertEqual(game.history[owner][-1].victory_points, 25)

    def test_golden_age_expires_after_economic_round(self):
        game, city = self.fixture()
        player = game.players[city.owner]
        player.golden_age_turns = 1
        self.end_all(game)
        self.assertEqual(player.golden_age_turns, 1)
        advance_economic_round(game, rng=Random(0))
        self.assertEqual(player.golden_age_turns, 0)

    def test_finance_precedes_production_and_units_reset(self):
        game,city = self.fixture()
        city.shields_stored = 100
        city.pop_rush_unhappiness_turns = 2
        player = game.players[city.owner]
        recalculate_all_moods(game,enter_disorder=True)
        expected_gold = player_commerce(game,player).net_gold
        self.end_all(game)
        reports = advance_economic_round(game,year=100,rng=Random(1))
        report = next(r for r in reports if r.owner == city.owner)
        self.assertEqual(report.treasury.net_gold,expected_gold)
        self.assertEqual(player.gold,1000+expected_gold)
        self.assertEqual(len(report.units_created),1)
        new = next(u for u in game.units if u.id == report.units_created[0])
        self.assertEqual(new.movement_remaining,game.scenario.rules.units[new.prototype].movement)
        self.assertEqual(new.defensive_bombards_remaining,1)
        self.assertEqual(city.pop_rush_unhappiness_turns,1)
        self.assertEqual((game.turn,game.year),(1,100))
        self.assertFalse(any(p.has_played_current_turn for p in game.players))
        game.validate()

    def test_exposed_ship_and_its_passenger_sink_at_movement_end(self):
        game, city = self.fixture()
        rules = game.scenario.rules
        ship = replace(rules.units[0], domain=UnitDomain.SEA, capacity=1, abilities=UnitAbility.SINK_IN_OCEAN)
        game.scenario.rules = replace(rules, units=(*rules.units, ship))
        vessel = create_city_unit(game, city, len(rules.units))
        passenger = create_city_unit(game, city, 0)
        vessel.x, vessel.y = passenger.x, passenger.y = 12, 10
        passenger.transported_by = vessel.id
        game.world = replace(game.world, tiles=tuple(
            replace(tile, base_terrain=13, overlay_terrain=13) if (tile.x, tile.y) == (12, 10) else tile
            for tile in game.world.tiles))
        game.scenario.world = game.world

        completed = end_player_movement(game, city.owner, rng=Random(1))

        self.assertEqual(completed.shipwrecks, (vessel.name,))
        self.assertNotIn(vessel, game.units)
        self.assertNotIn(passenger, game.units)
        self.assertEqual(game.turn, 0)

    def test_worker_contribution_cannot_be_applied_twice(self):
        game,unit = test_worker_jobs.WorkerJobTests().fixture()
        assign_worker_job(game,unit,0)
        end_player_movement(game,unit.owner,rng=Random(0))
        self.assertEqual(unit.worker_progress,2)
        with self.assertRaisesRegex(ValueError,'already ended'):
            end_player_movement(game,unit.owner,rng=Random(0))
        self.assertEqual(unit.worker_progress,2)

    def test_multiple_rounds_preserve_wealth_and_valid_state(self):
        game,city = self.fixture()
        city.select_inflow(Inflow.WEALTH)
        for year in (100,101,102):
            self.end_all(game)
            advance_economic_round(game,year=year,rng=Random(year))
            game.validate()
        self.assertEqual(game.turn,3)
        self.assertEqual(city.producing_inflow,Inflow.WEALTH)
