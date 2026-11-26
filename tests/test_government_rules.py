import struct
import unittest

from openciv3.binary import Record
from openciv3.government_rules import Government
from test_scenarios import sized, text_at


def government(count: int) -> bytes:
    data = bytearray(476 + count * 12)
    struct.pack_into("<6i", data, 4, 0, 0, 1, 0, 0, 1)
    text_at(data, 28, "Republic")
    text_at(data, 92, "GOVT_Republic")
    for index in range(4):
        text_at(data, 124 + index * 64, f"Consul {index}")
        text_at(data, 156 + index * 64, f"Consuless {index}")
    struct.pack_into("<5i", data, 380, 3, -1, 1, 2, count)
    for index in range(count):
        struct.pack_into("<3i", data, 400 + index * 12, index % 2, -10 * index, 20 * index)
    struct.pack_into("<19i", data, 400 + count * 12, 2, 4, 1, 0, 4, 12, 10, 2, 1, 1, 0, -1, 1, 3, 4, 2, 1, 1, 0)
    return sized(data)


class GovernmentTests(unittest.TestCase):
    def test_variable_relationship_matrix_and_tail(self) -> None:
        for count in (0, 1, 7):
            with self.subTest(count=count):
                item = Government.from_record(Record(memoryview(government(count)), "GOVT"))
                self.assertEqual(len(item.relations), count)
                self.assertEqual((item.name, item.prerequisite, item.science_rate_cap, item.worker_rate), ("Republic", 12, 10, 2))
                self.assertEqual((item.free_units, item.free_units_per_town, item.free_units_per_city, item.free_units_per_metropolis, item.unit_cost), (-1, 1, 3, 4, 2))
                self.assertTrue(item.requires_maintenance and item.trade_bonus and item.xenophobic)
                self.assertFalse(item.default_type or item.transition_type or item.tile_penalty or item.force_resettle)
                self.assertEqual(item.ruler_titles[3], ("Consul 3", "Consuless 3"))
                if count == 7:
                    self.assertTrue(item.relations[1].can_bribe)
                    self.assertEqual(item.relations[1].bribery_modifier, -10)
                    self.assertEqual(item.relations[6].resistance_modifier, 120)

    def test_invalid_matrix_count_and_truncated_tail(self) -> None:
        for count in (-1, 10000):
            data = bytearray(government(2))
            struct.pack_into("<i", data, 396, count)
            with self.assertRaises(ValueError):
                Government.from_record(Record(memoryview(data), "GOVT"))
        with self.assertRaises(ValueError):
            Government.from_record(Record(memoryview(government(2)[:-1]), "GOVT"))
