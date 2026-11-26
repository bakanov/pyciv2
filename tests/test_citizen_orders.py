from dataclasses import replace
import unittest

from openciv3.citizen_orders import assignments, assign_citizen, CitizenAssignment
from openciv3.game_state import GameState
import test_game_state


class CitizenOrderTests(unittest.TestCase):
    def fixture(self):
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        city = game.cities[0]
        return game,city,city.residents[0]

    def test_specialist_then_tile_preserves_resident_and_nationality(self):
        game,city,resident = self.fixture()
        before = resident.tile_worked,resident.nationality,city.size
        choices = assignments(game,city,resident)
        specialist = next(choice for choice in choices if choice.tile is None)
        assign_citizen(game,city,resident,specialist)
        self.assertIsNone(resident.tile_worked)
        target = next(choice for choice in assignments(game,city,resident) if choice.tile == before[0])
        assign_citizen(game,city,resident,target)
        self.assertEqual((resident.tile_worked,resident.nationality,city.size),before)
        game.validate()

    def test_occupied_center_and_foreign_tiles_rejected_without_mutation(self):
        game,city,resident = self.fixture()
        before = resident.tile_worked,resident.citizen_type
        other = city.residents[1]
        for point in ((city.x,city.y),other.tile_worked,(-100,-100)):
            with self.assertRaises(ValueError):
                assign_citizen(game,city,resident,CitizenAssignment(resident.citizen_type,point))
        choice = next(choice for choice in assignments(game,city,resident) if choice.tile == resident.tile_worked)
        del game.ownership[choice.tile]
        with self.assertRaises(ValueError): assign_citizen(game,city,resident,choice)
        self.assertEqual((resident.tile_worked,resident.citizen_type),before)

    def test_stale_resident_and_locked_specialist_rejected(self):
        game,city,resident = self.fixture()
        choice = next(choice for choice in assignments(game,city,resident) if choice.tile is None)
        kinds = list(game.scenario.rules.citizens)
        kinds[choice.citizen_type] = replace(kinds[choice.citizen_type],prerequisite=999)
        game.scenario.rules = replace(game.scenario.rules,citizens=tuple(kinds))
        with self.assertRaises(ValueError): assign_citizen(game,city,resident,choice)
        city.residents[0] = replace(resident)
        with self.assertRaises(ValueError): assignments(game,city,resident)

    def test_no_two_cities_can_use_one_tile(self):
        game,city,resident = self.fixture()
        choice = next(choice for choice in assignments(game,city,resident) if choice.tile == resident.tile_worked)
        other = replace(city,id=100,residents=[replace(resident,city=100)])
        game.cities.append(other)
        self.assertNotIn(choice,assignments(game,city,resident))
