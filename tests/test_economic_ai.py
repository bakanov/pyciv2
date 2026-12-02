from dataclasses import replace
from random import Random
import unittest

from civ3_ai.economic_ai import adjust_sliders,budget_is_tolerable
from civ3_ai.civilization_ai import CivilizationAI
from openciv3.citizen_moods import recalculate_all_moods
from openciv3.cities import CitizenMood
from openciv3.player_economy import player_commerce
from openciv3.rules import Yield
from openciv3.world import Overlay
import test_turn_phases


class EconomicAITests(unittest.TestCase):
    def fixture(self):
        game,city = test_turn_phases.TurnPhaseTests().fixture()
        player = game.players[city.owner]
        player.human = False
        govs = list(game.scenario.rules.governments)
        govs[player.government] = replace(govs[player.government],transition_type=False,military_police_limit=0)
        game.scenario.rules = replace(game.scenario.rules,governments=tuple(govs))
        return game,city,player

    def test_rates_sum_to_ten_and_preserve_population_nationalities(self):
        game,city,player = self.fixture()
        city.residents[0].nationality = 1
        before = [r.nationality for r in city.residents]
        adjust_sliders(game,player)
        self.assertEqual(player.science_rate+player.tax_rate+player.luxury_rate,10)
        self.assertLessEqual(player.luxury_rate,5)
        self.assertEqual([r.nationality for r in city.residents],before)
        self.assertTrue(budget_is_tolerable(game,player) or player.science_rate==0)
        worked = [r.tile_worked for r in city.residents if r.tile_worked is not None]
        self.assertEqual(len(worked),len(set(worked)))

    def test_luxury_cap_and_entertainers_prevent_disorder(self):
        game,city,player = self.fixture()
        game.scenario.difficulties = tuple(replace(level,content_citizens=0) for level in game.scenario.difficulties)
        city.buildings.clear()
        city.residents.extend(replace(city.residents[0],tile_worked=None) for _ in range(7))
        citizens = game.scenario.rules.citizens
        laborer = next(c for c in citizens if c.default_citizen)
        game.scenario.rules = replace(game.scenario.rules,citizens=(laborer,replace(laborer,default_citizen=False,prerequisite=-1,luxuries=1)))
        adjust_sliders(game,player)
        recalculate_all_moods(game,enter_disorder=True)
        self.assertFalse(city.disorder)
        self.assertTrue(any(not game.scenario.rules.citizens[r.citizen_type].default_citizen for r in city.residents))

    def test_assignment_food_target_grows_with_each_citizen(self):
        game, city, player = self.fixture()
        city.residents.pop()
        mine, farm = (10, 8), (11, 9)
        game.ownership = {(city.x, city.y): city.id, mine: city.id, farm: city.id}
        game.scenario.difficulties = tuple(replace(level, content_citizens=2)
                                          for level in game.scenario.difficulties)
        terrains = list(game.scenario.rules.terrains)
        terrains[3] = replace(terrains[3], yields=Yield(1, 6, 0))
        terrains[4] = replace(terrains[4], yields=Yield(3, 0, 0))
        game.scenario.rules = replace(game.scenario.rules, terrains=tuple(terrains))
        terrain_at = {mine: 3, farm: 4}
        game.world = replace(game.world, tiles=tuple(
            replace(tile, overlay_terrain=terrain_at[tile.x, tile.y], resource=-1, overlays=Overlay(0))
            if (tile.x, tile.y) in terrain_at else tile for tile in game.world.tiles))
        game.scenario.world = game.world

        adjust_sliders(game, player)

        self.assertEqual([resident.tile_worked for resident in city.residents], [mine, farm])

    def test_zero_gold_requires_positive_income_or_zero_science(self):
        game,city,player = self.fixture()
        player.gold=0
        adjust_sliders(game,player)
        self.assertTrue(player_commerce(game,player).net_gold>0 or player.science_rate==0)

    def test_no_city_and_human_guard(self):
        game,city,player = self.fixture()
        game.cities.clear()
        adjust_sliders(game,player)
        self.assertEqual((player.science_rate,player.tax_rate,player.luxury_rate),(10,0,0))
        player.human=True
        with self.assertRaisesRegex(ValueError,'nonhuman'):
            adjust_sliders(game,player)

    def test_complete_ai_entry_point_adjusts_sliders_and_rejects_repeat(self):
        game,city,player = self.fixture()
        ai=CivilizationAI()
        ai.play_turn(game,player.civilization,rng=Random(0))
        self.assertTrue(player.has_played_current_turn)
        self.assertEqual(player.science_rate+player.tax_rate+player.luxury_rate,10)
        with self.assertRaisesRegex(ValueError,'unfinished'):
            ai.play_turn(game,player.civilization,rng=Random(0))
