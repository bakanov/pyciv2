from dataclasses import replace
from random import Random
import unittest
from unittest.mock import patch

from civ3_ai.production_ai import PRODUCTION_REVIEW_INTERVAL
from openciv3.building_rules import BuildingEffect
from openciv3.turn_phases import end_player_movement, advance_economic_round
from openciv3.player_economy import player_commerce
from openciv3.citizen_moods import recalculate_all_moods
from openciv3.inflows import Inflow
from openciv3.scenario_model import REGICIDE, VICTORY_POINT_SCORING
from openciv3.victory import held_victory_locations
from openciv3.city_production import create_city_unit
from openciv3.unit_lifecycle import remove_unit
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitOrder
from openciv3.worker_jobs import advance_worker, assign_worker_job
from openciv3.world import Overlay
import test_city_lifecycle
import test_city_production
import test_production_eligibility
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

    def test_second_city_uses_current_record_after_first_city_grows(self):
        from openciv3.city_growth import advance_city_growth_result

        game, first = self.fixture()
        test_city_lifecycle.CityLifecycleTests().second(game, first)
        first_id, second_id = (city.id for city in game.cities)
        game.cities[0].food_stored = 100
        processed = []

        def observe(state, city, hydro, *, corruption):
            self.assertIs(city, next(item for item in state.cities if item.id == city.id))
            updated, growth = advance_city_growth_result(state, city, hydro, corruption=corruption)
            processed.append((city.id, growth))
            return updated, growth

        self.end_all(game)
        with patch('openciv3.turn_phases.advance_city_growth_result', side_effect=observe):
            advance_economic_round(game, rng=Random(0))
        self.assertIn((first_id, 1), processed)
        self.assertTrue(any(city_id == second_id for city_id, _ in processed))
        game.validate()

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

    def test_wonder_completion_combines_traits_and_starts_a_full_golden_age_once(self):
        game, city = self.fixture()
        owner = city.owner
        player = game.players[owner]
        civilizations = list(game.scenario.civilizations)
        civilizations[owner] = replace(civilizations[owner], traits=('Religious', 'Scientific'))
        game.scenario.civilizations = tuple(civilizations)
        rules = game.scenario.rules
        _, _, template = test_production_eligibility.BuildingEligibilityTests().fixture()
        building = replace(template, cost=1, gain_in_every_city=-1, gain_in_every_city_on_continent=-1)
        game.scenario.rules = replace(rules, buildings=(
            replace(building, name='Religious Wonder', effects=BuildingEffect.WONDER | BuildingEffect.RELIGIOUS),
            replace(building, name='Small Wonder', effects=BuildingEffect.SMALL_WONDER | BuildingEffect.SCIENTIFIC),
            replace(building, name='Scientific Wonder', effects=BuildingEffect.WONDER | BuildingEffect.SCIENTIFIC),
            replace(building, name='Another Wonder', effects=BuildingEffect.WONDER | BuildingEffect.SCIENTIFIC),
        ), global_rules=(replace(rules.global_rules[0], golden_age_duration=3),))
        city.buildings.clear()

        def finish_wonder(index):
            active_city = next(candidate for candidate in game.cities if candidate.id == city.id)
            active_city.select_building(index)
            active_city.shields_stored = 99
            self.end_all(game)
            report = next(item for item in advance_economic_round(game, rng=Random(0)) if item.owner == owner)
            self.assertIn((city.id, index), report.buildings_created)
            return report.golden_age_started

        self.assertFalse(finish_wonder(0))
        self.assertFalse(finish_wonder(1))
        self.assertIsNone(player.golden_age_turns)
        self.assertTrue(finish_wonder(2))
        self.assertEqual(player.golden_age_turns, 3)
        self.end_all(game)
        advance_economic_round(game, rng=Random(0))
        self.assertEqual(player.golden_age_turns, 2)
        player.golden_age_turns = 0
        self.assertFalse(finish_wonder(3))
        self.assertEqual(player.golden_age_turns, 0)

    def test_great_library_requires_two_contacts_and_stops_when_obsolete(self):
        game, city = self.fixture()
        player = game.players[city.owner]
        _, _, building = test_production_eligibility.BuildingEligibilityTests().fixture()
        library = replace(building, effects=BuildingEffect.WONDER | BuildingEffect.GAIN_ANY_TECH_KNOWN_BY_TWO_CIVS,
                          rendered_obsolete_by=2, gain_in_every_city=-1, gain_in_every_city_on_continent=-1)
        game.scenario.rules = replace(game.scenario.rules, buildings=(library,))
        city.select_building(0)
        city.shields_stored = 999
        player.known_technologies.difference_update((0, 1, 2))
        game.players[3].included = True
        for rival in (game.players[1], game.players[3]):
            rival.known_technologies.add(0)

        self.end_all(game)
        reports = advance_economic_round(game, rng=Random(0))
        report = next(item for item in reports if item.owner == city.owner)
        self.assertIn((city.id, 0), report.buildings_created)
        self.assertEqual(report.library_advances, ())
        self.assertNotIn(0, player.known_technologies)

        player.contacts.add(3)
        self.end_all(game)
        reports = advance_economic_round(game, rng=Random(0))
        report = next(item for item in reports if item.owner == city.owner)
        self.assertEqual(report.library_advances, (0,))
        self.assertIn(0, player.known_technologies)

        player.known_technologies.add(2)
        for rival in (game.players[1], game.players[3]):
            rival.known_technologies.add(1)
        self.end_all(game)
        reports = advance_economic_round(game, rng=Random(0))
        self.assertEqual(next(item for item in reports if item.owner == city.owner).library_advances, ())
        self.assertNotIn(1, player.known_technologies)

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

    def test_building_generates_units_after_its_own_interval_until_obsolete(self):
        game, city = self.fixture()
        owner = city.owner
        _, _, template = test_production_eligibility.BuildingEligibilityTests().fixture()
        generator = replace(template, cost=1, unit_produced=0, unit_frequency=2, rendered_obsolete_by=0,
                            gain_in_every_city=-1, gain_in_every_city_on_continent=-1)
        game.scenario.rules = replace(game.scenario.rules, buildings=(generator,))
        game.players[owner].known_technologies.discard(0)
        city.select_building(0)
        city.shields_stored = 99

        def finish_round():
            self.end_all(game)
            return next(report for report in advance_economic_round(game, rng=Random(0)) if report.owner == owner)

        building_report = finish_round()
        self.assertIn((city.id, 0), building_report.buildings_created)
        city = next(candidate for candidate in game.cities if candidate.id == city.id)
        source = city.buildings[0]
        self.assertEqual(source.unit_production_progress, 0)
        city.select_inflow(Inflow.WEALTH)
        self.assertEqual(finish_round().units_created, ())
        self.assertEqual(source.unit_production_progress, 1)
        unit_id, = finish_round().units_created
        unit = next(unit for unit in game.units if unit.id == unit_id)
        self.assertEqual((unit.owner, unit.prototype, unit.x, unit.y), (owner, 0, city.x, city.y))
        self.assertEqual(source.unit_production_progress, 0)
        self.assertEqual(city.producing_inflow, Inflow.WEALTH)
        game.players[owner].known_technologies.add(0)
        for _ in range(2):
            self.assertEqual(finish_round().units_created, ())
        self.assertEqual(source.unit_production_progress, 0)

    def test_treasury_disbanding_the_last_king_finishes_the_round(self):
        game, city = self.fixture()
        player = game.players[city.owner]
        rules = game.scenario.rules
        governments = list(rules.governments)
        government = governments[player.government]
        governments[player.government] = replace(government, free_units=0, free_units_per_town=0,
                                                  free_units_per_city=0, free_units_per_metropolis=0, unit_cost=1)
        king = replace(rules.units[0], abilities=UnitAbility.KING, require_support=True)
        game.scenario.rules = replace(rules, units=(king,), governments=tuple(governments))
        game.scenario.options = replace(game.scenario.options, victory_flags=REGICIDE)
        game.units.clear()
        royal_unit = create_city_unit(game, city, 0)
        player.gold = 0
        player.science_rate, player.luxury_rate, player.tax_rate = 10, 0, 0
        self.end_all(game)

        reports = advance_economic_round(game, rng=Random(0))

        report = next(item for item in reports if item.owner == city.owner)
        self.assertEqual(report.treasury.removed_units, (royal_unit.id,))
        self.assertTrue(player.defeated)
        self.assertNotIn(city, game.cities)
        self.assertEqual(game.turn, 1)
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

    def test_installation_completion_keeps_the_following_worker(self):
        game, builder = test_worker_jobs.WorkerJobTests().fixture('Build Outpost', cost=4)
        rules = game.scenario.rules
        game.scenario.rules = replace(
            rules, units=(replace(rules.units[0], orders=UnitOrder.BUILD_OUTPOST),),
            terrains=tuple(replace(terrain, allow_outposts=True) for terrain in rules.terrains),
        )
        point = builder.x, builder.y
        second = replace(builder, id=game.allocate_unit_id(), x=14, y=10)
        game.units.append(second)
        self.assertIsNone(assign_worker_job(game, builder, 0))
        self.assertIsNone(assign_worker_job(game, second, 0))
        self.assertIsNone(advance_worker(game, builder))
        other_ids = [unit.id for unit in game.units if unit.id != builder.id]

        result = end_player_movement(game, builder.owner, rng=Random(0))

        self.assertEqual([unit.id for unit in game.units], other_ids)
        self.assertEqual(result.jobs[0].workers, (builder.id,))
        self.assertTrue(game.world.tile_at(*point).overlays & Overlay.OUTPOST)
        self.assertEqual(second.worker_progress, 2)

    def test_multiple_rounds_preserve_wealth_and_valid_state(self):
        game, city = self.fixture()
        city_id = city.id
        city.shields_stored = 9
        city.select_inflow(Inflow.WEALTH)
        self.assertEqual(city.shields_stored, 9)
        for year in (100, 101, 102):
            self.end_all(game)
            advance_economic_round(game, year=year, rng=Random(year))
            city = next(candidate for candidate in game.cities if candidate.id == city_id)
            self.assertEqual(city.producing_inflow, Inflow.WEALTH)
            self.assertEqual(city.shields_stored, 0)
            game.validate()
        self.assertEqual(game.turn, 3)

    def test_autopilot_leaves_wealth_when_it_can_afford_a_defender(self):
        game, city = self.fixture()
        game.autopilot_mode = True
        game.turn = 1
        game.units.clear()
        city.buildings.clear()
        city.select_inflow(Inflow.WEALTH)
        rules = game.scenario.rules
        unit = replace(rules.units[0], attack=1, defense=2, require_support=True,
                       abilities=UnitAbility(0), orders=UnitOrder.FORTIFY,
                       available_to=(city.owner,), prerequisite=-1, required_resources=(),
                       upgrade_to=-1, upgrade_branches=(), unproducible=False)
        player = game.players[city.owner]
        government = replace(rules.governments[player.government], free_units=0, free_units_per_town=0,
                             free_units_per_city=0, unit_cost=20, transition_type=False)
        governments = tuple(government if index == player.government else other
                            for index, other in enumerate(rules.governments))
        game.scenario.rules = replace(rules, units=(unit,), buildings=(), governments=governments)
        game.scenario.difficulties = tuple(replace(level, additional_free_support=0, support_per_settlement=0,
                                                   content_citizens=4)
                                          for level in game.scenario.difficulties)
        player.gold = 0

        self.end_all(game)
        advance_economic_round(game, rng=Random(0))
        self.assertEqual(game.cities[0].producing_inflow, Inflow.WEALTH)

        game.players[city.owner].gold = 500
        self.end_all(game)
        advance_economic_round(game, rng=Random(0))
        self.assertEqual(game.cities[0].producing_unit, 0)
        self.assertIsNone(game.cities[0].producing_inflow)
        self.assertEqual(game.cities[0].shields_stored, 0)

    def test_scheduled_review_can_replace_an_unfinished_building_after_a_garrison_loss(self):
        for autopilot in (True, False):
            with self.subTest(autopilot=autopilot):
                game, city = self.fixture()
                game.autopilot_mode = autopilot
                game.turn = 2 * PRODUCTION_REVIEW_INTERVAL - 2 - city.id % PRODUCTION_REVIEW_INTERVAL
                game.units.clear()
                city.buildings.clear()
                rules = game.scenario.rules
                defender = replace(rules.units[0], attack=1, defense=2, abilities=UnitAbility(0),
                                   available_to=(city.owner,), orders=UnitOrder.FORTIFY, prerequisite=-1,
                                   required_resources=(), upgrade_to=-1, upgrade_branches=(), unproducible=False)
                base = test_production_eligibility.BuildingEligibilityTests().fixture()[2]
                project = replace(base, name='Long project', cost=50, required_advance=-1)
                game.scenario.rules = replace(rules, units=(defender,), buildings=(project,))
                game.scenario.difficulties = tuple(replace(level, content_citizens=4)
                                                   for level in game.scenario.difficulties)
                city.select_building(0)
                city.shields_stored = 9
                guard = create_city_unit(game, city, 0)

                self.end_all(game)
                advance_economic_round(game, rng=Random(0))
                city = game.cities[0]
                self.assertEqual(city.producing_building, 0)
                previous_shields = city.shields_stored

                remove_unit(game, guard)
                self.end_all(game)
                advance_economic_round(game, rng=Random(0))
                city = game.cities[0]
                self.assertEqual((city.producing_unit, city.producing_building),
                                 (0, None) if autopilot else (None, 0))
                self.assertGreater(city.shields_stored, previous_shields)
