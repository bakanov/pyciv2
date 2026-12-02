from dataclasses import replace
from pathlib import Path
import unittest

from openciv3.building_rules import BuildingEffect
from openciv3.cities import CityBuilding
from openciv3.city_economy import city_commerce, city_maintenance, split_commerce
from openciv3.game_state import GameState
from openciv3.json_rules import decode_rule_catalog, records
from openciv3.standalone import load_ruleset
import test_game_state
import test_cities


class CityCommerceTests(unittest.TestCase):
    def fixture(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        city = game.cities[0]
        player = game.players[city.owner]
        player.science_rate, player.luxury_rate = 5, 0
        governments = list(game.scenario.rules.governments)
        governments[player.government] = replace(governments[player.government], transition_type=False)
        citizens = tuple(replace(citizen, research=0, taxes=0, luxuries=0) for citizen in game.scenario.rules.citizens)
        game.scenario.rules = replace(game.scenario.rules, governments=tuple(governments), citizens=citizens)
        city.buildings = []
        return game, city, player

    def test_sliders_conserve_commerce_and_send_fractional_points_to_taxes(self):
        self.assertEqual(split_commerce(1, 5, 5), (1, 0, 0))
        self.assertEqual(split_commerce(3, 5, 5), (1, 1, 1))
        self.assertEqual(split_commerce(3, 5, 0), (2, 1, 0))
        for total in range(30):
            for science in range(11):
                for luxury in range(11 - science):
                    values = split_commerce(total, science, luxury)
                    self.assertEqual(sum(values), total)
                    self.assertGreaterEqual(min(values), 0)
        with self.assertRaises(ValueError):
            split_commerce(4, 8, 8)

    def test_local_building_bonuses_stack_after_split_and_stop_when_obsolete(self):
        game, city, player = self.fixture()
        base = city_commerce(game, city, 0)
        building = test_cities.CityInitializationTests().definition().rules.buildings[0]
        building = replace(building, effects=BuildingEffect.PLUS50_PERCENT_RESEARCH | BuildingEffect.DOUBLES_RESEARCH_OUTPUT
                           | BuildingEffect.PLUS50_PERCENT_COMMERCE, rendered_obsolete_by=3)
        game.scenario.rules = replace(game.scenario.rules, buildings=(building,))
        city.buildings = [CityBuilding(0, city.owner)]
        player.known_technologies.discard(3)
        boosted = city_commerce(game, city, 0)
        self.assertEqual(boosted.beakers, base.beakers * 5 // 2)
        self.assertEqual(boosted.taxes, base.taxes * 3 // 2)
        player.known_technologies.add(3)
        self.assertEqual(city_commerce(game, city, 0), base)

    def test_json_building_uses_explicit_commerce_and_luxury_bonuses(self):
        game, city, player = self.fixture()
        player.science_rate, player.luxury_rate = 0, 5
        base = city_commerce(game, city, 0)
        catalog = load_ruleset(Path(__file__).resolve().parents[1] / 'C7')
        bank = next(row for row in records(catalog, 'buildings') if row['name'] == 'Bank')
        bank.update(commerceBonus=0.75, luxuryBonus=1.0)
        building = next(item for item in decode_rule_catalog(catalog).buildings if item.name == 'Bank')
        game.scenario.rules = replace(game.scenario.rules, buildings=(building,))
        city.buildings = [CityBuilding(0, city.owner)]

        boosted = city_commerce(game, city, 0)
        self.assertEqual(boosted.taxes, base.taxes * 7 // 4)
        self.assertEqual(boosted.happiness, base.happiness * 2)

    def test_specialists_survive_disorder_and_anarchy_without_building_multipliers(self):
        game, city, player = self.fixture()
        citizens = list(game.scenario.rules.citizens)
        citizens[0] = replace(citizens[0], taxes=2, research=3, luxuries=1)
        game.scenario.rules = replace(game.scenario.rules, citizens=tuple(citizens))
        result = city_commerce(game, city, 0, disorder=True)
        self.assertEqual((result.taxes, result.beakers, result.happiness), (6, 9, 3))
        self.assertGreater(city_commerce(game, city, 0, disorder=True, respect_disorder=False).beakers, 9)
        governments = list(game.scenario.rules.governments)
        governments[player.government] = replace(governments[player.government], transition_type=True)
        game.scenario.rules = replace(game.scenario.rules, governments=tuple(governments))
        self.assertEqual(city_commerce(game, city, 0, respect_disorder=False), result)

    def test_maintenance_counts_constructed_buildings_even_if_obsolete(self):
        game, city, player = self.fixture()
        building = test_cities.CityInitializationTests().definition().rules.buildings[0]
        game.scenario.rules = replace(game.scenario.rules, buildings=(replace(building, maintenance_cost=3, rendered_obsolete_by=7),))
        player.known_technologies.add(7)
        city.buildings = [CityBuilding(0, city.owner)]
        self.assertEqual(city_maintenance(game, city), 3)

    def test_smith_waives_trade_maintenance_until_the_wonder_is_obsolete(self):
        game, city, player = self.fixture()
        base = test_cities.CityInitializationTests().definition().rules.buildings[0]
        harbor = replace(base, name='Гавань', civilopedia_entry='BLDG_Harbor', maintenance_cost=2,
                         effects=BuildingEffect(0))
        legacy_bank = replace(harbor, name='Bank', civilopedia_entry='', maintenance_cost=3)
        temple = replace(harbor, name='Temple', civilopedia_entry='BLDG_Temple', maintenance_cost=1)
        wonder = replace(harbor, effects=BuildingEffect.WONDER | BuildingEffect.PAYS_TRADE_MAINTENANCE,
                         maintenance_cost=0, rendered_obsolete_by=7)
        game.scenario.rules = replace(game.scenario.rules, buildings=(harbor, legacy_bank, temple, wonder))
        city.buildings = [CityBuilding(index, city.owner) for index in range(4)]
        game.great_wonders_built.add(3)
        player.known_technologies.discard(7)

        self.assertEqual(city_maintenance(game, city), 1)
        player.known_technologies.add(7)
        self.assertEqual(city_maintenance(game, city), 6)
