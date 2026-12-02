from dataclasses import replace
import struct
import unittest

from openciv3.binary import Record
from openciv3.building_rules import BuildingEffect
from openciv3.production_cost import building_cost, unit_cost
from openciv3.world_size import WorldSize
import test_cities


class ProductionCostTests(unittest.TestCase):
    def fixture(self):
        definition = test_cities.CityInitializationTests().definition()
        return definition.rules, replace(definition.difficulties[0], ai_cost_factor=7)

    def test_unit_cost_uses_difficulty_for_ai_and_truncates(self):
        rules, difficulty = self.fixture()
        unit = replace(rules.units[0], shield_cost=33)
        self.assertEqual(unit_cost(unit, True, difficulty), 33)
        self.assertEqual(unit_cost(unit, False, difficulty), 23)

    def test_building_cost_scaling_and_trait_discount_applies_once(self):
        rules, difficulty = self.fixture()
        building = replace(rules.buildings[0], cost=11, effects=BuildingEffect.RELIGIOUS | BuildingEffect.SCIENTIFIC)
        self.assertEqual(building_cost(building, True, difficulty, (), 1, 20), 110)
        self.assertEqual(building_cost(building, True, difficulty, ('Religious', 'Scientific'), 1, 20), 55)
        self.assertEqual(building_cost(building, False, difficulty, ('Religious',), 1, 20), 38)
        self.assertEqual(building_cost(building, True, difficulty, ('Religious', 'Scientific'), 1, 20,
                                       trait_discount=0.2), 22)

    def test_demigod_costs_match_rise_of_rome_rounding(self):
        rules, difficulty = self.fixture()
        legionary = replace(rules.units[0], shield_cost=90)
        oracle = replace(rules.buildings[0], cost=33, effects=BuildingEffect.RELIGIOUS)
        with self.subTest('Legionary III'):
            self.assertEqual(unit_cost(legionary, False, difficulty), 63)
        with self.subTest('The Oracle'):
            self.assertEqual(building_cost(oracle, False, difficulty, ('Religious',), 1, 20), 116)

    def test_palace_factor_is_clamped_and_invalid_optimum_rejected(self):
        rules, difficulty = self.fixture()
        palace = replace(rules.buildings[0], cost=10, effects=BuildingEffect.CENTER_OF_EMPIRE)
        for cities, expected in ((1, 300), (20, 600), (100, 1000)):
            self.assertEqual(building_cost(palace, True, difficulty, (), cities, 20), expected)
        with self.assertRaises(ValueError):
            building_cost(palace, True, difficulty, (), 1, 0)

    def test_world_size_record_fields(self):
        data = bytearray(84)
        struct.pack_into('<ii', data, 4, 24, 160)
        data[36:40] = b'Huge'
        struct.pack_into('<iiii', data, 68, 100, 12, 16, 140)
        size = WorldSize.from_record(Record(memoryview(data), 'WSIZ'))
        self.assertEqual((size.name, size.optimal_cities, size.tech_rate, size.width, size.height), ('Huge', 24, 160, 140, 100))
