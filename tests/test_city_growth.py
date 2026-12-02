from dataclasses import replace
import unittest

from openciv3.city_growth import advance_city_growth, can_grow, forecast_growth
from openciv3.city_economy import city_food
from openciv3.cities import CityBuilding, CitizenMood
from openciv3.building_rules import BuildingEffect as E
from openciv3.game_state import GameState
from openciv3.hydrology import Hydrology
import test_game_state
import test_cities


class CityGrowthTests(unittest.TestCase):
    def fixture(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        game.scenario.rules = replace(game.scenario.rules, global_rules=(replace(game.scenario.rules.global_rules[0],
            maximum_level1_city_size=6, maximum_level2_city_size=12),))
        return game, game.cities[0]

    def building(self, game, city, effects):
        source = test_cities.CityInitializationTests().definition().rules.buildings[0]
        game.scenario.rules = replace(game.scenario.rules, buildings=(replace(source, effects=effects, rendered_obsolete_by=99),))
        city.buildings = [CityBuilding(0, city.owner)]

    def test_growth_assigns_new_citizen_without_replacing_existing_assignments(self):
        game, city = self.fixture()
        before = [resident.tile_worked for resident in city.residents]
        city.food_stored = 100
        hydro = Hydrology.from_world(game.world)
        self.assertEqual(forecast_growth(game, city, city_food(game, city, hydro), hydro).turns, 1)
        self.assertEqual(advance_city_growth(game, city), 1)
        city = next(candidate for candidate in game.cities if candidate.id == city.id)
        self.assertEqual((city.size, city.food_stored), (4, 0))
        self.assertEqual([resident.tile_worked for resident in city.residents[:3]], before)
        self.assertEqual(city.residents[-1].mood, CitizenMood.UNHAPPY)
        self.assertFalse(city.disorder)
        game.validate()

    def test_granary_retains_half_old_box_even_when_obsolete(self):
        game, city = self.fixture()
        self.building(game, city, E.DOUBLES_CITY_GROWTH_RATE)
        game.players[city.owner].known_technologies.add(99)
        city.food_stored = 100
        self.assertEqual(advance_city_growth(game, city), 1)
        city = next(candidate for candidate in game.cities if candidate.id == city.id)
        self.assertEqual(city.food_stored, 10)

    def test_longevity_doubles_growth_up_to_the_city_size_limit(self):
        for size_limit, expected in ((6, 2), (4, 1)):
            with self.subTest(size_limit=size_limit):
                game, city = self.fixture()
                self.building(game, city, E.DOUBLES_CITY_GROWTH_RATE)
                rules = game.scenario.rules
                longevity = replace(rules.buildings[0], effects=E.WONDER | E.DOUBLE_CITY_GROWTH,
                                    gain_in_every_city=-1, gain_in_every_city_on_continent=-1)
                limits = replace(rules.global_rules[0], maximum_level1_city_size=size_limit)
                game.scenario.rules = replace(rules, buildings=(*rules.buildings, longevity), global_rules=(limits,))
                city.buildings.append(CityBuilding(1, city.owner))
                game.great_wonders_built.add(1)
                dry = Hydrology(frozenset())
                city.food_stored = 20
                forecast = forecast_growth(game, city, city_food(game, city, dry), dry)
                self.assertEqual((forecast.turns, forecast.population_gain), (1, expected))
                original_size = city.size
                self.assertEqual(advance_city_growth(game, city, dry), expected)
                updated = next(candidate for candidate in game.cities if candidate.id == city.id)
                self.assertEqual((updated.size, updated.food_stored), (original_size + expected, 10))
                game.validate()

    def test_growth_limits_fresh_water_and_nonobsolete_buildings(self):
        game, city = self.fixture()
        city.residents = [replace(city.residents[0]) for _ in range(6)]
        dry = Hydrology(frozenset())
        game.world = replace(game.world, tiles=tuple(replace(tile, river_connections=0, bonuses=0) for tile in game.world.tiles))
        game.scenario.world = game.world
        self.assertFalse(can_grow(game, city, dry))
        fresh = Hydrology(frozenset({(12, 10)}))
        self.assertTrue(can_grow(game, city, fresh))
        self.building(game, city, E.ALLOWS_CITY_SIZE2)
        self.assertTrue(can_grow(game, city, dry))
        city.residents *= 2
        self.assertFalse(can_grow(game, city, fresh))
        self.building(game, city, E.ALLOWS_CITY_SIZE3)
        self.assertTrue(can_grow(game, city, dry))
        game.players[city.owner].known_technologies.add(99)
        self.assertFalse(can_grow(game, city, fresh))

    def test_starvation_removes_last_resident_and_resets_food(self):
        game, city = self.fixture()
        for resident in city.residents:
            resident.tile_worked = None
            resident.citizen_type = 1
        removed = city.residents[-1]
        city.food_stored = 0
        self.assertEqual(advance_city_growth(game, city), -1)
        self.assertEqual((city.size, city.food_stored), (2, 0))
        self.assertTrue(all(resident is not removed for resident in city.residents))
        game.validate()

    def test_scenario_food_consumption_changes_the_growth_result(self):
        game, city = self.fixture()
        consumed = city_food(game, city).produced + 1
        rules = game.scenario.rules
        custom = replace(rules.global_rules[0], food_consumption_per_citizen=consumed)
        game.scenario.rules = replace(rules, global_rules=(custom,))

        food = city_food(game, city)
        self.assertEqual(food.consumed, city.size * consumed)
        self.assertLess(food.surplus, 0)
        city.food_stored = 0
        self.assertEqual(advance_city_growth(game, city), -1)
        self.assertEqual(city.size, 2)

    def test_blocked_growth_keeps_full_food_box(self):
        game, city = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, global_rules=(replace(game.scenario.rules.global_rules[0],
            maximum_level1_city_size=3, maximum_level2_city_size=3),))
        hydro = Hydrology.from_world(game.world)
        food = city_food(game, city, hydro)
        self.assertGreater(food.surplus, 0)
        forecast = forecast_growth(game, city, food, hydro)
        self.assertTrue(forecast.blocked_by_size)
        self.assertIsNone(forecast.turns)
        city.food_stored = 100
        self.assertEqual(advance_city_growth(game, city), 0)
        self.assertEqual(city.food_stored, food.food_box)
