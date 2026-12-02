from dataclasses import replace
import unittest

from openciv3.binary import Record
from openciv3.building_rules import Building, BuildingEffect
from openciv3.cities import built_great_wonders, initialize_cities
from openciv3.rules import CitizenType
from openciv3.world import OwnerKind, PlacedCity
import test_units
from test_building_rules import building


class CityInitializationTests(unittest.TestCase):
    def definition(self):
        definition = test_units.UnitInitializationTests().definition()
        wonder = Building.from_record(Record(memoryview(building()), "BLDG"))
        citizen = CitizenType(True, "Laborer", "CTZN_Laborer", "Laborers", -1, 0, 0, 0, 0, 0)
        definition.rules = replace(definition.rules, citizens=(citizen,),
                                   buildings=(replace(wonder, effects=BuildingEffect(0)), wonder))
        placed = PlacedCity(True, True, "Roma", OwnerKind.PLAYER_SLOT, (0, 1), 100, 1, 3, 0, 0, 1, 2, False)
        definition.world = replace(definition.world, cities=(placed,))
        return definition

    def test_city_ownership_buildings_culture_and_residents(self) -> None:
        definition = self.definition()
        cities = initialize_cities(definition)
        city = cities[0]
        self.assertEqual((city.owner, city.name, city.size, city.producing_unit), (2, "Roma", 3, 1))
        self.assertTrue(city.walls and city.capital)
        self.assertEqual(city.culture, {2: 100})
        self.assertEqual([(item.building, item.built_by, item.total_culture) for item in city.buildings], [(0, 2, 0), (1, 2, 0)])
        self.assertTrue(all(resident.nationality == 2 and resident.city == 0 and resident.tile_worked is None for resident in city.residents))
        self.assertEqual(built_great_wonders(cities, definition), {1})
        city.residents.pop()
        self.assertEqual(city.size, 2)
        self.assertEqual(initialize_cities(definition)[0].size, 3)

    def test_preplaced_city_starts_a_worker_independently_of_the_bonus_unit(self) -> None:
        definition = self.definition()
        settler, worker = definition.rules.units
        worker = replace(worker, name="Рабочий", civilopedia_entry="PRTO_Worker")
        global_rules = replace(definition.rules.global_rules[0], start_unit_type2=-1)
        definition.rules = replace(definition.rules, units=(settler, worker), global_rules=(global_rules,))
        self.assertEqual(initialize_cities(definition)[0].producing_unit, 1)

    def test_disabled_start_unit_leaves_production_unassigned_without_a_worker(self) -> None:
        definition = self.definition()
        global_rules = replace(definition.rules.global_rules[0], start_unit_type2=-1)
        definition.rules = replace(definition.rules, units=definition.rules.units[:1], global_rules=(global_rules,))
        self.assertIsNone(initialize_cities(definition)[0].producing_unit)

    def test_invalid_placement_dependencies_and_overlapping_cities_rejected(self) -> None:
        for changes in ({"owner": 99}, {"owner_kind": OwnerKind.NONE}, {"size": -1}, {"buildings": (99,)}, {"x": 1}):
            definition = self.definition()
            definition.world = replace(definition.world, cities=(replace(definition.world.cities[0], **changes),))
            with self.assertRaises(ValueError):
                initialize_cities(definition)
        definition = self.definition()
        definition.world = replace(definition.world, cities=definition.world.cities * 2)
        with self.assertRaisesRegex(ValueError, "overlaps"):
            initialize_cities(definition)
        definition = self.definition()
        definition.rules = replace(definition.rules, citizens=())
        with self.assertRaisesRegex(ValueError, "default citizen"):
            initialize_cities(definition)
