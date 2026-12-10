"""Default city projects for the human player through the normal turn flow."""

from dataclasses import replace
from random import Random
from unittest import TestCase

from openciv3.building_rules import BuildingEffect as E
from openciv3.cities import CityBuilding
from openciv3.city_founding import found_city
from openciv3.city_production import advance_building_production, create_city_unit
from openciv3.human_cities import CityRequest, HumanCities, ProductionOption
from openciv3.human_production import select_human_production, uses_human_production
from openciv3.inflows import Inflow, WealthRule
from openciv3.turn_controller import HumanTurn, RoundAdvanced, TurnController
from openciv3.turn_phases import advance_economic_round
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitOrder, UnitStrategy

import test_production_eligibility


class HumanProductionTests(TestCase):
    def setUp(self):
        self.game, self.city, source = test_production_eligibility.BuildingEligibilityTests().fixture()
        rules = self.game.scenario.rules
        self.building = replace(source, cost=2, culture=0, content_faces=0, content_faces_all_cities=0,
                                doubles_happiness=-1, commerce_bonus=None, luxury_bonus=None,
                                research_bonus=None, maintenance_cost=0)
        combat = replace(rules.units[0], name='Warrior', attack=4, defense=2, shield_cost=10, movement=1,
                         prerequisite=-1, required_resources=(), population_cost=0, worker_jobs=None,
                         abilities=UnitAbility(0), strategies=UnitStrategy.DEFENSE, orders=UnitOrder(0),
                         domain=UnitDomain.LAND, available_to=(self.city.owner,), require_support=False,
                         unproducible=False, upgrade_to=-1, upgrade_branches=())
        self.game.scenario.rules = replace(rules, buildings=(), units=(
            combat,
            replace(combat, name='Heavy Guard', attack=1, shield_cost=60),
            replace(combat, name='Settler', orders=UnitOrder.BUILD_CITY, shield_cost=90, population_cost=1),
            replace(combat, name='Общинник', attack=0, defense=0, shield_cost=20, strategies=UnitStrategy(0)),
            replace(combat, name='Worker', attack=0, defense=0, shield_cost=30, strategies=UnitStrategy.TERRAFORM,
                    orders=UnitOrder.BUILD_ROAD),
            replace(combat, name='Expansion Pioneer', shield_cost=100, strategies=UnitStrategy.SETTLE),
            replace(combat, name='Locked Guard', shield_cost=120, prerequisite=99),
        ))
        self.city.select_inflow(None)
        self.game.units.clear()

    def set_buildings(self, *buildings):
        self.game.scenario.rules = replace(self.game.scenario.rules, buildings=buildings)

    def add_settlement(self, *, village=False, project=None):
        new_id = self.game.allocate_city_id()
        second = replace(self.city, name='Second', id=new_id, x=16, capital=False, buildings=[],
                         residents=[replace(self.city.residents[0], city=new_id, tile_worked=None)],
                         is_village=village, producing_inflow=Inflow.WEALTH if village else None,
                         producing_unit=project, producing_building=None)
        self.game.cities.append(second)
        return second

    def choose(self):
        return select_human_production(self.game, self.city)[1]

    def test_buildings_follow_the_requested_order_before_any_units(self):
        base = self.building
        self.set_buildings(
            replace(base, name='Barracks', effects=E.VETERAN_GROUND_UNITS),
            replace(base, name='Happiness hall', content_faces=4),
            replace(base, name='Market', commerce_bonus=0.25),
            replace(base, name='Harbor', effects=E.ALLOWS_WATER_TRADE, water_yield_effects=E.INCREASES_FOOD_IN_WATER),
            replace(base, name='Temple', culture=1, content_faces=1),
            replace(base, name='Library', research_bonus=0.25, culture=2, cost=10),
            replace(base, name='Locked University', effects=E.DOUBLES_RESEARCH_OUTPUT, required_advance=99),
        )
        self.city.shields_stored = 7
        for expected in ('Library', 'Temple', 'Harbor', 'Market', 'Happiness hall', 'Barracks'):
            with self.subTest(expected=expected):
                self.assertEqual(self.choose(), expected)
                self.assertEqual(self.city.shields_stored, 7)
                self.city.buildings.append(CityBuilding(self.city.producing_building, self.city.owner))
        self.assertEqual(self.choose(), 'Общинник')

    def test_any_idle_worker_prevents_more_training(self):
        self.add_settlement()
        working = create_city_unit(self.game, self.city, 4)
        working.worker_job = 0
        idle = create_city_unit(self.game, self.city, 3)
        self.assertEqual(self.choose(), 'Heavy Guard')
        idle.worker_job = 0
        self.assertEqual(self.choose(), 'Общинник')

    def test_cap_uses_villages_and_includes_pending_workers(self):
        for _ in range(2):
            worker = create_city_unit(self.game, self.city, 4)
            worker.worker_job = 0
        self.assertEqual(self.choose(), 'Heavy Guard')
        village = self.add_settlement(village=True)
        self.assertEqual(self.choose(), 'Общинник')
        self.assertEqual(select_human_production(self.game, village)[1], 'Wealth')

        village.is_village = False
        village.select_unit(4)
        self.assertEqual(self.choose(), 'Heavy Guard')

    def test_settlers_and_pioneers_never_enter_an_automatic_queue(self):
        rules = self.game.scenario.rules
        settings = replace(rules.global_rules[0], shields_cost_per_gold=4)
        self.game.scenario.rules = replace(rules, units=(rules.units[2], rules.units[5]), global_rules=(settings,))
        self.assertEqual(self.choose(), 'Wealth')
        settings = replace(settings, wealth=WealthRule.UNAVAILABLE)
        self.game.scenario.rules = replace(self.game.scenario.rules, global_rules=(settings,))
        self.assertIsNone(self.choose())
        self.assertIsNone(self.city.producing_unit)
        settings = replace(settings, wealth=WealthRule.COMMERCE, shields_cost_per_gold=0)
        self.game.scenario.rules = replace(self.game.scenario.rules, global_rules=(settings,))
        self.assertIsNone(self.choose())

    def test_founding_a_city_selects_a_building(self):
        self.set_buildings(replace(self.building, name='Library', research_bonus=0.5))
        settler = create_city_unit(self.game, self.city, 2)
        settler.x = 14
        new = found_city(self.game, settler, 'New City', rng=Random(1))
        self.assertEqual(new.producing_building, 0)
        self.assertIsNone(new.producing_unit)

    def test_new_authored_city_starts_with_a_building(self):
        self.set_buildings(replace(self.building, name='Library', research_bonus=0.5))
        self.city.select_unit(4)
        player = self.game.players[self.city.owner]
        player.skip_first_turn = False
        player.has_played_current_turn = False
        self.assertIsInstance(TurnController(self.game, Random(0)).advance(), HumanTurn)
        self.assertEqual(self.city.producing_building, 0)

    def test_authored_city_starts_its_building_when_the_player_sits_out(self):
        self.set_buildings(replace(self.building, name='Library', research_bonus=0.5))
        self.city.select_unit(4)
        for player in self.game.players:
            player.has_played_current_turn = player.civilization != self.city.owner
        self.game.players[self.city.owner].skip_first_turn = True
        controller = TurnController(self.game, Random(0))
        self.assertIsInstance(controller.advance(), RoundAdvanced)
        self.assertEqual(controller.game.cities[0].producing_building, 0)

    def test_manual_settler_remains_queued_until_completion(self):
        self.set_buildings(replace(self.building, name='Library', research_bonus=0.5))
        player = self.game.players[self.city.owner]
        player.skip_first_turn = False
        player.has_played_current_turn = False
        controller = TurnController(self.game, Random(0))
        self.assertIsInstance(controller.advance(), HumanTurn)
        HumanCities(controller).choose(CityRequest(self.city.id, self.game.turn), ProductionOption('unit', 2, 'Settler'))
        self.assertEqual(self.city.producing_unit, 2)
        for actor in self.game.players:
            actor.has_played_current_turn = True
        advance_economic_round(self.game, rng=Random(1))
        city = self.game.cities[0]
        self.assertEqual(city.producing_unit, 2)
        city.shields_stored = 90
        for actor in self.game.players:
            actor.has_played_current_turn = True
        advance_economic_round(self.game, rng=Random(1))
        self.assertTrue(any(unit.prototype == 2 for unit in self.game.units))
        self.assertEqual(self.game.cities[0].producing_building, 0)

    def test_lost_wonder_replaces_the_project_without_consuming_shields(self):
        self.set_buildings(replace(self.building, name='Library', research_bonus=0.5),
                           replace(self.building, name='Lost Wonder', effects=E.WONDER))
        self.city.select_building(1)
        self.city.shields_stored = 9
        self.game.great_wonders_built.add(1)
        self.assertIsNone(advance_building_production(self.game, self.city, 0))
        self.assertEqual((self.city.producing_building, self.city.shields_stored), (0, 9))

    def test_policy_applies_to_the_player_seat_only(self):
        self.assertTrue(uses_human_production(self.game, self.city.owner))
        self.assertFalse(uses_human_production(self.game, 1))
        for mode in ('observer_mode', 'autopilot_mode', 'legacy_human_production'):
            with self.subTest(mode=mode):
                setattr(self.game, mode, True)
                self.assertFalse(uses_human_production(self.game, self.city.owner))
                setattr(self.game, mode, False)
