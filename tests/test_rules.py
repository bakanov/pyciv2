import struct
import unittest

from openciv3.binary import Record
from openciv3.rules import Resource, ResourceKind, RuleCatalog, Technology, TechnologyEffect, Terrain, Yield
from openciv3.scenario import Scenario
from test_scenarios import biq, sized, text_at


def technology(name: str = "Engineering") -> bytes:
    data = bytearray(116)
    text_at(data, 4, name)
    text_at(data, 36, "TECH_Engineering")
    struct.pack_into("<9i", data, 68, 36, 1, 4, 100, 200, 2, -1, 0, -1)
    struct.pack_into("<Ii", data, 104, int(TechnologyEffect.BRIDGES | TechnologyEffect.OPTIONAL_FOR_ERA), 5)
    return sized(data)


def resource() -> bytes:
    data = bytearray(92)
    text_at(data, 4, "Iron")
    text_at(data, 28, "GOOD_Iron")
    struct.pack_into("<8i", data, 60, 2, 160, 800, 3, 2, 0, 1, 0)
    return sized(data)


def terrain() -> bytes:
    data = bytearray(235)
    struct.pack_into("<i", data, 4, 9)
    data[8:10] = b"\x81\x01"  # Resources 0, 7, and 8, crossing a byte boundary.
    text_at(data, 10, "Grassland")
    text_at(data, 42, "TERR_Grassland")
    struct.pack_into("<10i", data, 74, 1, 2, 3, 10, 1, 2, 0, 1, 5, -1)
    data[114:122] = bytes((1, 1, 0, 1, 1, 0, 1, 0))
    data[126] = 1
    struct.pack_into("<8i", data, 127, 3, 4, 5, 6, 7, 8, 9, 10)
    text_at(data, 159, "Landmark Grassland")
    text_at(data, 191, "TERR_LM_Grassland")
    struct.pack_into("<2i", data, 227, 17, 2)
    return sized(data)


class RuleTests(unittest.TestCase):
    def test_technology_prerequisites_flags_and_layout(self) -> None:
        tech = Technology.from_record(Record(memoryview(technology()), "TECH"))
        self.assertEqual((tech.name, tech.cost, tech.era, tech.icon, tech.x, tech.y),
                         ("Engineering", 36, 1, 4, 100, 200))
        self.assertEqual(tech.prerequisites, (2, 0))
        self.assertTrue(tech.effects & TechnologyEffect.BRIDGES)
        self.assertTrue(tech.effects & TechnologyEffect.OPTIONAL_FOR_ERA)
        self.assertFalse(tech.effects & TechnologyEffect.OCEAN_TRADE)
        self.assertEqual(tech.flavors, 5)

    def test_resource_bonuses_and_category(self) -> None:
        item = Resource.from_record(Record(memoryview(resource()), "GOOD"))
        self.assertEqual((item.kind, item.prerequisite, item.bonus), (ResourceKind.STRATEGIC, 2, Yield(0, 1, 0)))
        self.assertEqual((item.appearance_ratio, item.disappearance_probability), (160, 800))

    def test_terrain_variable_bitmap_and_landmarks(self) -> None:
        item = Terrain.from_record(Record(memoryview(terrain()), "TERR"))
        self.assertEqual(item.possible_resources, (0, 7, 8))
        self.assertEqual((item.name, item.yields, item.movement_cost), ("Grassland", Yield(2, 0, 1), 1))
        self.assertEqual((item.worker_job, item.pollution_effect), (5, -1))
        self.assertTrue(item.allow_cities and item.impassable_by_wheeled)
        self.assertFalse(item.impassable or item.allow_forts)
        self.assertEqual((item.landmark_name, item.landmark_yields), ("Landmark Grassland", Yield(3, 4, 5)))
        self.assertEqual((item.landmark_movement_cost, item.landmark_defense_bonus), (9, 10))
        self.assertEqual((item.flags, item.disease_strength), (17, 2))

    def test_sections_override_independently_including_empty_sections(self) -> None:
        defaults = Scenario.from_bytes(biq({"TECH": [technology()], "GOOD": [resource()], "TERR": [terrain()]}))
        scenario = Scenario.from_bytes(biq({"TECH": [technology("Custom")], "GOOD": []}))
        rules = RuleCatalog.from_scenarios(scenario, defaults)
        self.assertEqual(rules.technologies[0].name, "Custom")
        self.assertEqual(rules.resources, ())
        self.assertEqual(rules.terrains[0].name, "Grassland")

    def test_malformed_terrain_bitmap_rejected(self) -> None:
        for count in (-1, 100000):
            data = bytearray(terrain())
            struct.pack_into("<i", data, 4, count)
            with self.assertRaises(ValueError):
                Terrain.from_record(Record(memoryview(data), "TERR"))
        with self.assertRaises(ValueError):
            Terrain.from_record(Record(memoryview(terrain()[:-1]), "TERR"))


class PopulationAndWorkerRuleTests(unittest.TestCase):
    def test_experience_hit_points_and_retreat_bonus(self) -> None:
        from openciv3.rules import ExperienceLevel
        data = bytearray(44)
        text_at(data, 4, "Veteran")
        struct.pack_into("<2i", data, 36, 4, 50)
        level = ExperienceLevel.from_record(Record(memoryview(sized(data)), "EXPR"))
        self.assertEqual((level.name, level.base_hit_points, level.retreat_bonus), ("Veteran", 4, 50))

    def test_specialist_yields_and_unlock(self) -> None:
        from openciv3.rules import CitizenType
        data = bytearray(128)
        text_at(data, 8, "Engineer")
        text_at(data, 40, "CTZN_Engineer")
        text_at(data, 72, "Engineers")
        struct.pack_into("<6i", data, 104, 70, 0, 0, 0, 1, 2)
        citizen = CitizenType.from_record(Record(memoryview(sized(data)), "CTZN"))
        self.assertFalse(citizen.default_citizen)
        self.assertEqual((citizen.singular_name, citizen.plural_name, citizen.prerequisite), ("Engineer", "Engineers", 70))
        self.assertEqual((citizen.luxuries, citizen.research, citizen.taxes, citizen.corruption, citizen.construction), (0, 0, 0, 1, 2))

    def test_worker_job_default_fallback_preserves_resource_zero(self) -> None:
        data = bytearray(116)
        text_at(data, 4, "Railroad")
        text_at(data, 36, "TFRM_Railroad")
        struct.pack_into("<4i", data, 68, 12, 50, 0, -1)
        text_at(data, 84, "Build Railroad")
        defaults = Scenario.from_bytes(biq({"TFRM": [sized(data)]}))
        empty = Scenario.from_bytes(biq({}))
        job = RuleCatalog.from_scenarios(empty, defaults).worker_jobs[0]
        self.assertEqual((job.turns_to_complete, job.prerequisite, job.required_resources, job.order),
                         (12, 50, (0,), "Build Railroad"))
