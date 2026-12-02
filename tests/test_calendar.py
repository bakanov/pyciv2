from dataclasses import replace
from pathlib import Path
from random import Random
import unittest

from openciv3.calendar import Calendar, TimeUnit
from openciv3.building_effects import culture_rates
from openciv3.json_rules import decode_standalone_scenario, object_field
from openciv3.legacy_json_save import decode_legacy_cities
from openciv3.standalone import load_ruleset
from openciv3.turn_phases import advance_economic_round
import test_cities
import test_turn_phases


class CalendarTests(unittest.TestCase):
    def test_standard_scale_boundaries_and_inverse(self):
        calendar = Calendar()
        for turn,year in ((0,-4000),(1,-3950),(25,-2750),(26,-2710),(50,-1750),(540,2050)):
            self.assertEqual(calendar.raw(turn),year)
            self.assertEqual(calendar.turn_from_raw(year),turn)
        self.assertEqual(calendar.display(1),'3950 BC')
        self.assertEqual(calendar.display(540),'2050 AD')
        with self.assertRaises(ValueError):
            calendar.turn_from_raw(-3999)

    def test_month_rollover_has_no_zero_month_or_fractional_year(self):
        calendar = Calendar(TimeUnit.MONTHS,1941,start_month=12,scale=((5,1),))
        self.assertEqual(calendar.display(0),'Dec, 1941 AD')
        self.assertEqual(calendar.display(1),'Jan, 1942 AD')
        self.assertEqual(calendar.display(12),'Dec, 1942 AD')
        self.assertEqual(calendar.date(13).year,1943)

    def test_week_day_hour_rollovers(self):
        weeks = Calendar(TimeUnit.WEEKS,1900,start_week=52,scale=())
        self.assertEqual(weeks.display(1),'Week 1, 1901 AD')
        days = Calendar(TimeUnit.DAYS,1900,start_day=365,scale=())
        self.assertEqual(days.display(1),'Day 1, 1901 AD')
        hours = Calendar(TimeUnit.HOURS,1900,start_day=365,start_hour=23,scale=())
        self.assertEqual(hours.display(1),'Hour 0, Day 1')
        self.assertEqual(hours.date(1).year,1901)

    def test_zero_intervals_and_continuation_beyond_padding(self):
        calendar = Calendar(start_year=0,scale=((0,100),(2,0),(1,5)))
        self.assertEqual(calendar.raw(2),0)
        self.assertEqual(calendar.turn_from_raw(0),0)
        self.assertEqual(calendar.raw(3),5)
        self.assertEqual(calendar.turn_from_raw(5),3)
        self.assertEqual(calendar.raw(100000),100002)
        with self.assertRaises(ValueError):
            calendar.raw(-1)
        with self.assertRaises(ValueError):
            Calendar(scale=((1,-1),))
        with self.assertRaises(ValueError):
            Calendar(TimeUnit.MONTHS,start_month=0)

    def test_json_calendar_preserves_custom_start_and_labels(self):
        project = Path(__file__).resolve().parents[1] / 'C7'
        catalog = load_ruleset(project)
        object_field(catalog, 'timeOptions').update(
            baseUnit='hours', startYear=1900, startDay=365, startHour=23,
            negativeLabel='Before', positiveLabel='After', timeScale=[[2], [1]],
        )
        scenario, _ = decode_standalone_scenario(catalog, project)
        calendar = scenario.options.calendar
        self.assertEqual(calendar.display(0), 'Hour 23, Day 365')
        self.assertEqual(calendar.display(1), 'Hour 0, Day 1')
        self.assertEqual(calendar.date(1).year, 1901)
        self.assertEqual(replace(calendar, unit=TimeUnit.YEARS).display(0), '1900 After')

    def test_older_rules_without_time_options_get_standard_calendar(self):
        project = Path(__file__).resolve().parents[1] / 'C7'
        catalog = load_ruleset(project)
        catalog.pop('timeOptions')
        scenario, _ = decode_standalone_scenario(catalog, project)
        self.assertEqual(scenario.options.calendar, Calendar())
        self.assertEqual(scenario.options.turn_limit, 540)
        self.assertEqual(scenario.options.calendar.display(1), '3950 BC')

    def test_legacy_monthly_save_preserves_building_age_and_culture(self):
        game, original_city = test_turn_phases.TurnPhaseTests().fixture()
        scenario = game.scenario
        source = test_cities.CityInitializationTests().definition().rules.buildings[0]
        temple = replace(source, name='Temple', culture=2)
        library = replace(source, name='Library', culture=3)
        scenario.rules = replace(scenario.rules, buildings=(temple, library))
        yearly = scenario.options
        scenario.options = replace(yearly, time_unit=TimeUnit.MONTHS, start_year=1941, start_month=12)
        save = {
            'players': [{'id': 'player-1', 'civilization': scenario.civilizations[original_city.owner].name}],
            'buildings': [{'name': temple.name}, {'name': library.name}],
            'unitPrototypes': [],
            'citizenTypes': [],
            'cities': [{
                'id': 'city-1', 'owner': 'player-1', 'name': original_city.name, 'size': 1,
                'location': {'x': original_city.x, 'y': original_city.y},
                'buildings': [{'building': temple.name}, {'building': library.name, 'year': 13}],
            }],
        }
        city, = decode_legacy_cities(save, scenario)
        self.assertEqual([building.year for building in city.buildings], [1941, 1942])
        self.assertEqual(culture_rates([city], game.players, game.world, scenario.rules, 1942), {city.id: 5})

        scenario.options = yearly
        city, = decode_legacy_cities(save, scenario)
        self.assertEqual([building.year for building in city.buildings], [0, 13])

    def test_economic_round_uses_scenario_calendar(self):
        helper = test_turn_phases.TurnPhaseTests()
        game,city = helper.fixture()
        game.scenario.options = replace(game.scenario.options,start_year=-4000,time_unit=0,
                                        time_scale=((25,50),(25,40)))
        helper.end_all(game)
        advance_economic_round(game,rng=Random(0))
        self.assertEqual(game.year,-3950)
        self.assertEqual(game.turn,1)
        game.validate()
