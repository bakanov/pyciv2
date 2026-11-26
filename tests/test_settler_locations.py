from dataclasses import replace
import unittest

from openciv3.game_state import GameState
from civ3_ai.settler_locations import settlement_scores, count_open_sites, SettlerWeights
from openciv3.world import Overlay
import test_game_state


class SettlerLocationTests(unittest.TestCase):
    def fixture(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        player = game.players[game.human_player]
        game.scenario.rules = replace(game.scenario.rules, terrains=tuple(replace(t, allow_cities=True) for t in game.scenario.rules.terrains))
        game.world = replace(game.world, tiles=tuple(replace(t, overlays=Overlay(0), resource=-1, continent=1) for t in game.world.tiles))
        game.visibility[player.civilization].known = {(t.x,t.y) for t in game.world.tiles}
        return game, player

    def test_city_spacing_reserved_sites_and_exclusions(self):
        game, player = self.fixture()
        scores = settlement_scores(game, player, (10,10), reserved=frozenset({(2,2)}), excluded=frozenset({(18,18)}))
        for point in ((10,10),(12,10),(14,10),(2,2),(4,2),(6,2),(18,18)):
            self.assertNotIn(point, scores)
        self.assertTrue(scores)

    def test_visibility_continent_terrain_and_camps_filter_candidates(self):
        game, player = self.fixture()
        game.cities.clear()
        game.visibility[player.civilization].known = {(0,0),(2,0),(4,0)}
        game.world = replace(game.world, tiles=tuple(replace(t, continent=2) if (t.x,t.y)==(2,0)
            else replace(t, overlays=Overlay.BARBARIAN_CAMP) if (t.x,t.y)==(4,0) else t for t in game.world.tiles))
        self.assertEqual(set(settlement_scores(game, player, (0,0), reserved=frozenset())), {(0,0)})
        game.scenario.rules = replace(game.scenario.rules, terrains=tuple(replace(t, allow_cities=False) for t in game.scenario.rules.terrains))
        self.assertEqual(settlement_scores(game, player, (0,0), reserved=frozenset()), {})

    def test_distance_penalty_preserves_positive_sites_and_count_is_nonmutating(self):
        game, player = self.fixture()
        game.cities.clear()
        scores = settlement_scores(game, player, (0,0), reserved=frozenset(),
            weights=SettlerWeights(distance_radius=0, distance_penalty=-100000))
        self.assertEqual(scores[18,18], 1)
        candidates = {(0,0): 10.0, (2,0): 9.0, (6,0): 8.0}
        self.assertEqual(count_open_sites(game,candidates), 2)
        self.assertEqual(len(candidates), 3)
