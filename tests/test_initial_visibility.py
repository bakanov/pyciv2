from dataclasses import replace
import unittest

from openciv3.binary import Record
from openciv3.game_state import GameState
from openciv3.scenario_model import ScenarioOptions
from openciv3.world import Overlay
import test_game_state
from test_scenarios import game


class InitialVisibilityTests(unittest.TestCase):
    def test_map_flag_offset_accounts_for_both_variable_arrays(self):
        for civs in ((), (1,), (3, 1, 2)):
            for enabled in (False, True):
                data = bytearray(game(civs))
                data[7315 + 8 * len(civs)] = int(enabled)
                options = ScenarioOptions.from_record(Record(memoryview(data), 'GAME'), 4)
                self.assertEqual(options.map_visible, enabled)

    def test_full_reveal_is_exploration_not_active_sight(self):
        definition = test_game_state.GameStateTests().definition()
        baseline = GameState.from_scenario(definition)
        definition.options = replace(definition.options, map_visible=True)
        state = GameState.from_scenario(definition)
        points = {(tile.x, tile.y) for tile in state.world.tiles}
        for civilization, knowledge in state.visibility.items():
            self.assertEqual(knowledge.known, points)
            self.assertEqual(knowledge.visible, baseline.visibility[civilization].visible)
            self.assertEqual(knowledge.frontier, set())
            self.assertEqual(set(knowledge.known_overlays), points)
        state.visibility[1].known.clear()
        self.assertEqual(state.visibility[2].known, points)

    def test_tile_reveal_flags_seed_every_players_snapshots(self):
        definition = test_game_state.GameStateTests().definition()
        point = (0, 0)
        definition.world = replace(definition.world, tiles=tuple(
            replace(tile, fog_of_war=-1, overlays=Overlay.MINE, ruin=1) if (tile.x, tile.y) == point
            else replace(tile, fog_of_war=0) for tile in definition.world.tiles))
        state = GameState.from_scenario(definition)
        for knowledge in state.visibility.values():
            self.assertIn(point, knowledge.known)
            self.assertEqual(knowledge.known_overlays[point], Overlay.MINE)
            self.assertIn(point, knowledge.known_ruins)
            self.assertNotIn(point, knowledge.visible)
        knowledge = state.visibility[state.human_player]
        self.assertIn((1, 1), knowledge.frontier)
        knowledge.observe(state.world, set())
        self.assertIn(point, knowledge.known)
        self.assertEqual(knowledge.known_overlays[point], Overlay.MINE)
