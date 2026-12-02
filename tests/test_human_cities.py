from dataclasses import replace
from random import Random
import unittest

from openciv3.human_cities import HumanCities
from openciv3.inflows import Inflow
from openciv3.turn_controller import TurnController
import test_production_eligibility


class HumanCityTests(unittest.TestCase):
    def fixture(self):
        game,city,building = test_production_eligibility.BuildingEligibilityTests().fixture()
        rules = game.scenario.rules
        game.scenario.rules = replace(rules,units=tuple(replace(unit,available_to=(city.owner,),
            shield_cost=10,prerequisite=-1,required_resources=(),upgrade_to=-1) for unit in rules.units))
        game.players[game.human_player].skip_first_turn = False
        game.players[game.human_player].has_played_current_turn = False
        controller = TurnController(game,Random(1))
        controller.advance()
        controls = HumanCities(controller)
        return game,city,controls,controls.open(city.x,city.y)

    def test_choices_set_exclusive_production_and_preserve_shields(self):
        game,city,controls,request = self.fixture()
        city.shields_stored = 7
        choices = controls.options(request)
        for kind in ('building','wealth','unit'):
            option = next(option for option in choices if option.kind == kind)
            controls.choose(request,option)
            self.assertEqual(city.shields_stored,7)
            city.validate_production(len(game.scenario.rules.units),len(game.scenario.rules.buildings))
            if kind == 'wealth': self.assertEqual(city.producing_inflow,Inflow.WEALTH)
            elif kind == 'unit': self.assertEqual(city.producing_unit,option.index)
            else: self.assertEqual(city.producing_building,option.index)

    def test_changed_prerequisites_reject_stale_option_without_mutation(self):
        game,city,controls,request = self.fixture()
        option = next(option for option in controls.options(request) if option.kind == 'building')
        rules = game.scenario.rules
        game.scenario.rules = replace(rules,buildings=(replace(rules.buildings[0],required_advance=99),))
        before = city.producing_unit,city.producing_building,city.producing_inflow
        with self.assertRaises(ValueError): controls.choose(request,option)
        self.assertEqual((city.producing_unit,city.producing_building,city.producing_inflow),before)

    def test_population_cost_is_shown_on_selectable_production_options(self):
        game, city, controls, request = self.fixture()
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, units=tuple(replace(unit, population_cost=city.size)
                                                         for unit in rules.units))
        option = next(option for option in controls.options(request) if option.kind == 'unit')
        detail, = controls.production_details(request, (option,))
        self.assertEqual(detail.estimate, f'Pop. {city.size + 1}+')
        self.assertIn(f'needs population {city.size + 1}', detail.label())
        controls.choose(request, option)
        self.assertEqual(city.producing_unit, option.index)

    def test_stale_turn_removed_city_and_changed_owner(self):
        for change in ('turn','removed','owner'):
            game,city,controls,request = self.fixture()
            option = controls.options(request)[-1]
            if change == 'turn': controls.controller.end_human_turn(turn=game.turn)
            elif change == 'removed': game.cities.remove(city)
            else: city.owner = 0
            with self.assertRaises(ValueError): controls.choose(request,option)

    def test_city_lookup_uses_stable_id(self):
        game,city,controls,_ = self.fixture()
        city.id = 100
        request = controls.open(city.x,city.y)
        self.assertEqual(request.city,100)
        self.assertIs(controls.city(request),city)
        with self.assertRaises(ValueError): controls.open(-100,-100)
