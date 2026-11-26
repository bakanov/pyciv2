from dataclasses import replace
import unittest

from openciv3.game_state import GameState
from openciv3.world import OwnerKind, PlacedCity
from openciv3.world_size import WorldSize
import test_citizen_allocation


class GameStateTests(unittest.TestCase):
    def definition(self):
        definition, _, _, _ = test_citizen_allocation.CitizenAllocationTests().fixture()
        city = PlacedCity(False, True, "Capital", OwnerKind.CIVILIZATION, (), 0, 2, 3, 10, 10, 1, 0, False)
        definition.world = replace(definition.world, cities=(city,))
        definition.world_size = WorldSize(16, 100, 'Test', 20, 4, 4, 20)
        return definition

    def test_initialization_connects_players_cities_ownership_assignments_and_sight(self) -> None:
        state = GameState.from_scenario(self.definition())
        self.assertEqual((state.human_player, state.difficulty, state.turn), (2, 0, 0))
        self.assertEqual(state.cities[0].size, 3)
        self.assertEqual(state.ownership[(10, 10)], 0)
        self.assertIn((10, 10), state.visibility[2].visible)
        self.assertTrue(all(resident.tile_worked is not None for resident in state.cities[0].residents))
        state.validate()

    def test_selection_snapshot_and_mutable_state_are_independent(self) -> None:
        definition = self.definition()
        first, second = GameState.from_scenario(definition), GameState.from_scenario(definition)
        definition.select("One", "Regent")
        self.assertEqual(first.scenario.selected_civilization, "Two")
        first.players[2].gold = -10
        first.cities[0].food_stored = 99
        first.visibility[2].known.clear()
        self.assertEqual(second.players[2].gold, 100)
        self.assertEqual(second.cities[0].food_stored, 0)
        self.assertTrue(second.visibility[2].known)

    def test_mapless_scenario_cannot_publish_incomplete_game_state(self) -> None:
        definition = self.definition()
        definition.world = None
        definition.world_size = None
        with self.assertRaisesRegex(ValueError, "world size"):
            GameState.from_scenario(definition)

    def test_validation_detects_broken_assignment_and_human_identity(self) -> None:
        state = GameState.from_scenario(self.definition())
        state.cities[0].residents[0].tile_worked = (10, 10)
        with self.assertRaisesRegex(ValueError, "contains a city"):
            state.validate()
        state = GameState.from_scenario(self.definition())
        state.players[1].human = True
        with self.assertRaisesRegex(ValueError, "exactly"):
            state.validate()
