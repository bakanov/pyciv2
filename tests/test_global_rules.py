import struct
import unittest

from openciv3.binary import Record
from openciv3.global_rules import GlobalRules
from test_scenarios import sized, text_at


def global_rules(parts: int, cultures: int) -> bytes:
    data = bytearray(300 + parts * 4 + cultures * 64)
    for offset, name in ((4, "Town"), (36, "City"), (68, "Metropolis")):
        text_at(data, offset, name)
    struct.pack_into("<i", data, 100, parts)
    for i in range(parts):
        struct.pack_into("<i", data, 104 + i * 4, i + 1)
    middle = 104 + parts * 4
    struct.pack_into("<i", data, middle + 88, 25)
    struct.pack_into("<i", data, middle + 96, 2)
    struct.pack_into("<3i", data, middle + 116, 3, 0, 1)
    struct.pack_into("<2i", data, middle + 156, 25, cultures)
    for i in range(cultures):
        text_at(data, middle + 164 + i * 64, f"Culture {i}")
    struct.pack_into("<8i", data, middle + 164 + cultures * 64, 10, 2, 100, 20, 50, 4, -1, 3)
    return sized(data)


class GlobalRuleTests(unittest.TestCase):
    def test_both_variable_arrays_and_game_initialization_values(self) -> None:
        for parts, cultures in ((0, 0), (1, 3), (10, 7)):
            with self.subTest(parts=parts, cultures=cultures):
                rules = GlobalRules.from_record(Record(memoryview(global_rules(parts, cultures)), "RULE"))
                self.assertEqual(rules.city_size_names, ("Town", "City", "Metropolis"))
                self.assertEqual(rules.spaceship_parts, tuple(range(1, parts + 1)))
                self.assertEqual(rules.culture_levels, tuple(f"Culture {i}" for i in range(cultures)))
                self.assertEqual((rules.starting_treasury, rules.food_consumption_per_citizen, rules.movement_along_roads), (25, 2, 3))
                self.assertEqual((rules.start_unit_type1, rules.start_unit_type2), (0, 1))
                self.assertEqual((rules.maximum_research_time, rules.minimum_research_time, rules.upgrade_cost), (50, 4, 3))
                self.assertEqual(rules.flag_unit_type, -1)

    def test_invalid_counts_and_truncated_tail(self) -> None:
        for offset in (100, 268):  # Culture count follows one spaceship quantity.
            for count in (-1, 100000):
                data = bytearray(global_rules(1, 2))
                struct.pack_into("<i", data, offset, count)
                with self.assertRaises(ValueError):
                    GlobalRules.from_record(Record(memoryview(data), "RULE"))
        with self.assertRaises(ValueError):
            GlobalRules.from_record(Record(memoryview(global_rules(1, 2)[:-1]), "RULE"))

    def test_road_movement_uses_the_biq_rate(self) -> None:
        data = bytearray(global_rules(0, 0))
        struct.pack_into("<i", data, 104 + 116, 5)
        rules = GlobalRules.from_record(Record(memoryview(data), "RULE"))
        self.assertEqual(rules.road_movement_cost, 0.2)
