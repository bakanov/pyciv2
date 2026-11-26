from dataclasses import replace
import unittest

from openciv3.game_state import GameState
from openciv3.player_economy import player_commerce, unit_support, UnitSupport
from openciv3.cities import Resident, CityBuilding
from openciv3.building_rules import BuildingEffect
from openciv3.city_economy import city_commerce
from openciv3.corruption import corruption_levels
from openciv3.units import Unit
import test_game_state
import test_cities


class PlayerEconomyTests(unittest.TestCase):
    def fixture(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        player = game.players[game.human_player]
        governments = list(game.scenario.rules.governments)
        governments[player.government] = replace(governments[player.government], free_units=0,
            free_units_per_town=2, free_units_per_city=3, free_units_per_metropolis=4, unit_cost=2)
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, governments=tuple(governments),
            units=(replace(rules.units[0], require_support=True), *rules.units[1:]),
            global_rules=(replace(game.scenario.rules.global_rules[0], maximum_level1_city_size=6, maximum_level2_city_size=12),))
        source = Unit(0, 0, player.civilization, player.civilization, 'Unit', 10, 10, 10, 10, 0, 3, 1)
        game.units = [replace(source, id=i, owner=player.civilization, nationality=player.civilization) for i in range(10)]
        return game, player

    def test_settlement_sizes_captives_and_all_free_government(self):
        game, player = self.fixture()
        for population, allowed in ((6, 2), (7, 3), (12, 3), (13, 4)):
            game.cities[0].residents = [Resident(0, player.civilization, 0) for _ in range(population)]
            self.assertEqual(unit_support(game, player), UnitSupport(10, allowed, (10-allowed)*2))
        game.units[0].nationality = 1
        self.assertEqual(unit_support(game, player), UnitSupport(10, 5, 10))
        governments = list(game.scenario.rules.governments)
        governments[player.government] = replace(governments[player.government], free_units=-1)
        game.scenario.rules = replace(game.scenario.rules, governments=tuple(governments))
        self.assertEqual(unit_support(game, player), UnitSupport(10, 10, 0))

    def test_ai_allowances_and_nonnegative_cost(self):
        game, player = self.fixture()
        game.scenario.difficulties = (replace(game.scenario.difficulties[0], additional_free_support=4, support_per_settlement=3),)
        self.assertEqual(unit_support(game, player).allowed, 2)
        player.human = False
        self.assertEqual(unit_support(game, player), UnitSupport(10, 9, 2))
        game.units.clear()
        self.assertEqual(unit_support(game, player), UnitSupport(0, 9, 0))

    def test_cityless_players_have_no_income_or_expenses(self):
        game, player = self.fixture()
        game.cities.clear()
        self.assertGreater(unit_support(game, player).cost, 0)
        self.assertEqual(player_commerce(game, player).net_gold, 0)
        self.assertEqual(player_commerce(game, player).unit_support, 0)

    def test_income_specialists_maintenance_interest_and_net(self):
        game, player = self.fixture()
        city = game.cities[0]
        source = test_cities.CityInitializationTests().definition().rules.buildings[0]
        building = replace(source, effects=BuildingEffect.TREASURY_EARNS_INTEREST, maintenance_cost=3)
        citizens = list(game.scenario.rules.citizens)
        citizens[1] = replace(citizens[1], taxes=2)
        game.scenario.rules = replace(game.scenario.rules, buildings=(building,), citizens=tuple(citizens))
        city.buildings = [CityBuilding(0, player.civilization)]
        city.residents[0].citizen_type = 1
        city.residents[0].tile_worked = None
        player.gold = 199
        result = player_commerce(game, player)
        commerce = city_commerce(game, city, corruption_levels(game)[city.id])
        self.assertEqual(result.specialist_taxes, 2)
        self.assertEqual(result.taxes + result.specialist_taxes, commerce.taxes)
        self.assertEqual((result.interest, result.maintenance, result.unit_support), (9, 3, 16))
        self.assertEqual(result.net_gold, commerce.taxes + 9 - 3 - 16)
        player.gold = 2000
        self.assertEqual(player_commerce(game, player).interest, 50)
