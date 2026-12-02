from dataclasses import replace
import unittest

from openciv3.binary import Record
from openciv3.rules import ExperienceLevel
from openciv3.unit_rules import UnitPrototype
from openciv3.units import initialize_units
from openciv3.world import OwnerKind, PlacedUnit, StartingLocation
import test_players
import test_scenarios
from test_unit_rules import prototype


class UnitInitializationTests(unittest.TestCase):
    def definition(self):
        definition = test_players.PlayerInitializationTests().definition()
        definition.world = test_scenarios.WorldTests().make_world()
        definition.scenario.sections["SLOC"] = []
        first = replace(UnitPrototype.from_record(Record(memoryview(prototype()), "PRTO")), worker_strength=1.0)
        definition.rules = replace(definition.rules, units=(first, replace(first, name="Worker", hp_bonus=0)),
                                   experience_levels=tuple(ExperienceLevel(name, hp, 0) for name, hp in
                                                           (("Conscript", 2), ("Regular", 3), ("Veteran", 4), ("Elite", 5))))
        definition.slots = tuple(replace(slot, starting_units=()) for slot in definition.slots)
        return definition

    def placed(self, kind=OwnerKind.CIVILIZATION, owner=1):
        return PlacedUnit(kind, 2, owner, 0, 7, 0, 0, "Named Legion", False)

    def test_placed_ownership_names_experience_and_unique_ids(self) -> None:
        definition = self.definition()
        definition.world = replace(definition.world, units=(self.placed(), self.placed(OwnerKind.PLAYER_SLOT, 1),
                                                           self.placed(OwnerKind.BARBARIAN, 99)))
        units = initialize_units(definition)
        self.assertEqual([unit.owner for unit in units], [1, 2, 0])
        self.assertEqual([unit.id for unit in units], [0, 1, 2])
        self.assertEqual((units[0].name, units[0].experience, units[0].hit_points, units[0].movement_remaining),
                         ("Named Legion", 2, 6, 1.0))
        self.assertEqual(units[1].nationality, 2)
        self.assertEqual(units[0].ai_strategy, 7)

    def test_custom_start_units_override_global_and_free_starts_assign_once(self) -> None:
        definition = self.definition()
        definition.slots = (replace(definition.slots[0], starting_units=((3, 1),)), definition.slots[1])
        starts = (StartingLocation(OwnerKind.PLAYER_SLOT, 0, 0, 0),
                  StartingLocation(OwnerKind.NONE, -1, 2, 0), StartingLocation(OwnerKind.NONE, -1, 1, 1),
                  StartingLocation(OwnerKind.BARBARIAN, 99, 3, 1))
        definition.world = replace(definition.world, starts=starts)
        units = initialize_units(definition)
        self.assertEqual([(unit.owner, unit.prototype) for unit in units], [(1, 1)] * 3 + [(2, 0), (2, 1)])
        self.assertTrue(all(unit.experience == 1 for unit in units))
        self.assertEqual([unit.hit_points for unit in units], [3, 3, 3, 5, 3])

    def test_tile_start_fallback_and_explicit_empty_section(self) -> None:
        definition = self.definition()
        self.assertEqual(initialize_units(definition), [])
        del definition.scenario.sections["SLOC"]
        self.assertEqual(len(initialize_units(definition)), 4)
        definition.world = None
        with self.assertRaisesRegex(ValueError, "Generate a map"):
            initialize_units(definition)

    def test_king_substitution_and_invalid_references(self) -> None:
        definition = self.definition()
        civilizations = list(definition.civilizations)
        civilizations[1] = replace(civilizations[1], king_unit=1)
        definition.civilizations = tuple(civilizations)
        definition.world = replace(definition.world, units=(replace(self.placed(), use_civilization_king=True),))
        self.assertEqual(initialize_units(definition)[0].prototype, 1)
        for changes in ({"prototype": 99}, {"experience": 99}, {"owner": 99}, {"x": 1}, {"owner_kind": OwnerKind.NONE}):
            definition.world = replace(definition.world, units=(replace(self.placed(), **changes),))
            with self.assertRaises(ValueError):
                initialize_units(definition)
