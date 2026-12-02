from pathlib import Path
import struct
import unittest

from openciv3.binary import Record
from openciv3.building_rules import Building, BuildingEffect
from openciv3.rules import RuleCatalog
from openciv3.scenario import Scenario
from test_scenarios import biq, sized, text_at


def building() -> bytes:
    data = bytearray(272)
    text_at(data, 4, "A test wonder")
    text_at(data, 68, "Test Wonder")
    text_at(data, 100, "BLDG_Test")
    struct.pack_into("<26i", data, 132, -1, 2, 3, 4, 60, 6, 7, 8, 9, 10, 2, 1, 2, 3, 4, 5, 16, 17, 18, 19, 20, -1, 22, 23, 0, -1)
    data[236:252] = ((1 << 2) | (1 << 34) | (1 << 35) | (1 << 69) | (1 << 105) | (1 << 113)).to_bytes(16, "little")
    struct.pack_into("<5i", data, 252, 3, 7, 0, 12, 5)
    return sized(data)


class BuildingTests(unittest.TestCase):
    def test_costs_dependencies_and_production(self) -> None:
        item = Building.from_record(Record(memoryview(building()), "BLDG"))
        self.assertEqual((item.name, item.description, item.civilopedia_entry), ("Test Wonder", "A test wonder", "BLDG_Test"))
        self.assertEqual((item.cost, item.culture, item.maintenance_cost), (60, 6, 2))
        self.assertEqual((item.required_building, item.number_of_required_buildings, item.required_advance, item.rendered_obsolete_by), (4, 5, 22, 23))
        self.assertEqual((item.required_resource1, item.required_resource2), (0, -1))
        self.assertEqual((item.gain_in_every_city, item.gain_in_every_city_on_continent), (2, 3))
        self.assertEqual((item.number_of_armies_required, item.flavors, item.unit_produced, item.unit_frequency), (3, 7, 12, 5))

    def test_effects_span_improvement_small_and_great_wonder_words(self) -> None:
        item = Building.from_record(Record(memoryview(building()), "BLDG"))
        self.assertEqual(item.effects, BuildingEffect.PLUS50_PERCENT_RESEARCH | BuildingEffect.WONDER |
                         BuildingEffect.SMALL_WONDER | BuildingEffect.FORBIDDEN_PALACE |
                         BuildingEffect.DOUBLE_CITY_GROWTH | BuildingEffect(1 << 63))
        self.assertTrue(item.effects & BuildingEffect.TOURIST_ATTRACTION)
        self.assertFalse(item.effects & BuildingEffect.ALLOWS_NUCLEAR_WEAPONS)

    def test_dutch_2_wonder_metadata_does_not_block_json_rules(self) -> None:
        from openciv3.json_io import read_object
        from openciv3.json_rules import decode_foundational_rules, records

        project = Path(__file__).resolve().parents[1] / 'C7'
        catalog = read_object(project / 'GameModes/civ3/ruleset.json')
        buildings = records(catalog, 'buildings')
        index = next(i for i, row in enumerate(buildings) if 'greatWonderProperties' in row)
        buildings[index]['wonderFlags'] = ['doubleCityDefenses', 'plusTwoShipMovement', 'increasedArmyValue']
        decoded = decode_foundational_rules(catalog)
        self.assertTrue(decoded.buildings[index].effects & BuildingEffect.WONDER)

    def test_json_regular_and_wonder_corruption_flags_are_independent(self) -> None:
        from openciv3.json_io import read_object
        from openciv3.json_rules import decode_foundational_rules, records

        project = Path(__file__).resolve().parents[1] / 'C7'
        catalog = read_object(project / 'GameModes/civ3/ruleset.json')
        mask = BuildingEffect.REDUCES_CORRUPTION | BuildingEffect.FORBIDDEN_PALACE

        def corruption_effects() -> dict[str, BuildingEffect]:
            return {building.name: building.effects & mask
                    for building in decode_foundational_rules(catalog).buildings}

        effects = corruption_effects()
        self.assertEqual(effects['Courthouse'], BuildingEffect.REDUCES_CORRUPTION)
        self.assertEqual(effects['Forbidden Palace'], BuildingEffect.FORBIDDEN_PALACE)
        self.assertEqual(effects['Secret Police HQ'], BuildingEffect.FORBIDDEN_PALACE)

        palace = next(row for row in records(catalog, 'buildings') if row['name'] == 'Forbidden Palace')
        palace['flags'] = ['reducesCorruption']
        palace.pop('productionPrerequisites')
        self.assertEqual(corruption_effects()['Forbidden Palace'], mask)

    def test_fallback_and_truncated_records(self) -> None:
        defaults = Scenario.from_bytes(biq({"BLDG": [building()]}))
        rules = RuleCatalog.from_scenarios(Scenario.from_bytes(biq({})), defaults)
        self.assertEqual(rules.buildings[0].name, "Test Wonder")
        with self.assertRaises(ValueError):
            Building.from_record(Record(memoryview(building()[:-1]), "BLDG"))
