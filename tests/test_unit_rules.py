from dataclasses import replace
import struct
import unittest

from openciv3.binary import Record
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitOrder, UnitPrototype, UnitStrategy
from test_scenarios import sized, text_at


def prototype(targets: tuple[int, ...] = (7, 9)) -> bytes:
    data = bytearray(259 + len(targets) * 4)
    struct.pack_into("<i", data, 4, 1)
    text_at(data, 8, "Test Legion")
    text_at(data, 40, "PRTO_Legion")
    struct.pack_into("<16i", data, 72, 6, 2, 0, 30, 3, 8, 4, 0, 1, 2, 1, 5, -1, 0, -1, 2)
    struct.pack_into("<III", data, 136, (1 << 2) | (1 << 29), (1 << 0) | (1 << 19), (1 << 0) | (1 << 31))
    struct.pack_into("<3i", data, 156, 0, 17, 2)
    # Worker orders are the third 32-bit word, air missions the fourth.
    data[168:188] = ((1 << 2) | (1 << 40) | (1 << 65) | (1 << 98)).to_bytes(20, "little")
    struct.pack_into("<i", data, 188, 3)
    data[192] = 1
    data[205] = 1
    struct.pack_into("<i", data, 206, 1)
    struct.pack_into("<i", data, 226, 12)
    struct.pack_into("<i", data, 234, len(targets))
    for index, target in enumerate(targets):
        struct.pack_into("<i", data, 238 + index * 4, target)
    tail = 238 + len(targets) * 4
    data[tail + 8] = 1
    struct.pack_into("<f", data, tail + 9, 1.5)
    struct.pack_into("<i", data, tail + 17, 11)
    return sized(data)


class UnitRuleTests(unittest.TestCase):
    def parse(self, data: bytes) -> UnitPrototype:
        return UnitPrototype.from_record(Record(memoryview(data), "PRTO"))

    def test_combat_requirements_and_flags(self) -> None:
        unit = self.parse(prototype())
        self.assertEqual((unit.name, unit.attack, unit.defense, unit.movement, unit.hp_bonus), ("Test Legion", 4, 3, 1, 2))
        self.assertEqual((unit.prerequisite, unit.upgrade_to, unit.required_resources), (5, -1, (0, 2)))
        self.assertEqual(unit.domain, UnitDomain.LAND)
        self.assertTrue(unit.abilities & UnitAbility.KING and unit.abilities & UnitAbility.BLITZ)
        self.assertFalse(unit.abilities & UnitAbility.ARMY)
        self.assertTrue(unit.strategies & UnitStrategy.OFFENSE and unit.strategies & UnitStrategy.KING)
        self.assertEqual(unit.orders, UnitOrder.FORTIFY | UnitOrder.UPGRADE_UNIT | UnitOrder.BUILD_CITY | UnitOrder.INTERCEPT)
        self.assertEqual(unit.ignore_movement_cost, (0, 13))
        self.assertTrue(unit.require_support and unit.zone_of_control)

    def test_variable_targets_preserve_unaligned_float_and_tail(self) -> None:
        for targets in ((), (7,), (7, 9, 100)):
            with self.subTest(targets=targets):
                unit = self.parse(prototype(targets))
                self.assertEqual(unit.stealth_targets, targets)
                self.assertEqual((unit.worker_strength, unit.air_defense, unit.enslave_result), (1.5, 11, 12))
                self.assertTrue(unit.create_craters)

    def test_civilization_bit_31_and_barbarian_uniqueness(self) -> None:
        unit = self.parse(prototype())
        self.assertEqual(unit.available_to, (0, 31))
        self.assertEqual(unit.unique_civilization, 31)
        self.assertIsNone(replace(unit, available_to=(0,)).unique_civilization)
        self.assertIsNone(replace(unit, available_to=(0, 1, 31)).unique_civilization)

    def test_truncated_target_array_or_tail_rejected(self) -> None:
        for count in (-1, 1000):
            data = bytearray(prototype())
            struct.pack_into("<i", data, 234, count)
            with self.assertRaises(ValueError):
                self.parse(bytes(data))
        with self.assertRaises(ValueError):
            self.parse(prototype()[:-1])
