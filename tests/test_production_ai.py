from dataclasses import replace
import unittest

from civ3_ai.production_ai import UNAVAILABLE_SCORE, score_building, weak_economy
from openciv3.building_rules import BuildingEffect as E
from openciv3.cities import CitizenMood
from openciv3.diplomacy import Relationship
import test_production_eligibility


class ProductionAITests(unittest.TestCase):
    def fixture(self):
        game, city, building = test_production_eligibility.BuildingEligibilityTests().fixture()
        building = replace(building, cost=0, culture=0, maintenance_cost=2, content_faces=0)
        game.scenario.rules = replace(game.scenario.rules, buildings=(building,))
        return game, city, building

    def test_peace_expansion_and_weak_economy(self):
        game, city, _ = self.fixture()
        self.assertEqual(score_building(game, city, 0, 0, expanding=False), 18)
        self.assertEqual(score_building(game, city, 0, 0, expanding=True), -3)
        player = game.players[city.owner]
        player.science_rate, player.gold = 0, 99
        self.assertTrue(weak_economy(player))
        self.assertEqual(score_building(game, city, 0, 0, expanding=False), -2)
        player.gold = 100
        self.assertFalse(weak_economy(player))

    def test_walls_receive_wartime_bonus(self):
        game, city, building = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, buildings=(replace(building, bombard_defense=8),))
        self.assertEqual(score_building(game, city, 0, 0, expanding=True), 5)
        game.diplomacy.relationships[city.owner, 1] = Relationship(at_war=True)
        self.assertEqual(score_building(game, city, 0, 0, expanding=True), 17)

    def test_explicit_wall_flag_distinguishes_bombard_defense(self):
        game, city, building = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, buildings=(
            replace(building, bombard_defense=8, provides_walls=False),
            replace(building, bombard_defense=0, provides_walls=True),
        ))
        self.assertEqual(score_building(game, city, 0, 0, expanding=True), -3)
        self.assertEqual(score_building(game, city, 1, 0, expanding=True), 5)

    def test_happiness_and_culture_target_city_needs(self):
        game, city, building = self.fixture()
        for resident in city.residents:
            resident.mood = CitizenMood.UNHAPPY
        game.scenario.rules = replace(game.scenario.rules, buildings=(replace(building, content_faces=2),))
        self.assertEqual(score_building(game, city, 0, 0, expanding=False), 38)
        game.scenario.rules = replace(game.scenario.rules, buildings=(replace(building, culture=1),))
        self.assertGreater(score_building(game, city, 0, 0, expanding=False), 18)

    def test_corruption_building_is_rejected_in_capital(self):
        game, city, building = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, buildings=(replace(building, effects=E.REDUCES_CORRUPTION),))
        self.assertEqual(score_building(game, city, 0, 0.5, expanding=False), UNAVAILABLE_SCORE)
        city.capital = False
        self.assertGreater(score_building(game, city, 0, 0.5, expanding=False), 18)
