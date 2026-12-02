from dataclasses import replace
import os
from pathlib import Path
import struct
import tempfile
import unittest

from openciv3.binary import Record
from openciv3.pedia import PediaIcons
from openciv3.scenario import Scenario
from openciv3.scenario_model import Civilization, Difficulty, PlayerSlot, ScenarioDefinition
from openciv3.world import Overlay, OwnerKind, PlacedCity, PlacedUnit, WorldMap, resolve_owner


def sized(data: bytearray) -> bytes:
    struct.pack_into("<i", data, 0, len(data) - 4)
    return bytes(data)


def text_at(data: bytearray, offset: int, value: str) -> None:
    value_bytes = value.encode("cp1252")
    data[offset:offset + len(value_bytes)] = value_bytes


def race(name: str) -> bytes:
    # Two city names, one military leader, one era, one scientific leader.
    names = 8 + 48 + 4 + 32
    attrs = names + 208 + 520
    data = bytearray(attrs + 92 + 32)
    struct.pack_into("<i", data, 4, 2)
    text_at(data, 8, "First City")
    text_at(data, 32, "Second City")
    struct.pack_into("<i", data, 56, 1)
    text_at(data, 60, "General")
    for offset, value in ((0, "Leader"), (32, "Emperor"), (56, "RACE_TEST"), (88, "Testish"), (128, name), (168, "Test People")):
        text_at(data, names + offset, value)
    text_at(data, names + 208, "forward.flc")
    text_at(data, names + 468, "reverse.flc")
    struct.pack_into("<13i", data, attrs, 2, 1, 0, 2, 0, 3, 4, 5, 6, 7, 8, -1, -1)
    data[attrs + 52] = 0b10000101
    struct.pack_into("<i", data, attrs + 88, 1)
    text_at(data, attrs + 92, "Scientist")
    return sized(data)


def difficulty() -> bytes:
    data = bytearray(124)
    text_at(data, 4, "Regent")
    struct.pack_into("<14i", data, 68, *range(1, 15))
    return sized(data)


def game(civilizations: tuple[int, ...]) -> bytes:
    count = len(civilizations)
    data = bytearray(7337 + count * 8)
    struct.pack_into("<i", data, 12, count)
    for index, civ in enumerate(civilizations):
        struct.pack_into("<i", data, 16 + 4 * index, civ)
    data[16 + 4 * count] = 9
    text_at(data, 120 + 4 * count, "Custom; Second")
    return sized(data)


def slot(civilization: int, human: bool) -> bytes:
    data = bytearray(113)  # One starting unit pair and two starting technologies.
    struct.pack_into("<ii", data, 4, 1, int(human))
    text_at(data, 12, "Custom Leader")
    struct.pack_into("<iii", data, 52, 1, 3, 12)
    struct.pack_into("<iiii", data, 64, 1, 2, 7, 8)
    struct.pack_into("<8i", data, 80, 2, 0, 100, 3, civilization, 5, 1, 0)
    data[112] = 1
    return sized(data)


def biq(sections: dict[str, list[bytes]]) -> bytes:
    header = bytearray(736)
    header[:8] = b"BICXVER#"
    struct.pack_into("<i", header, 24, 12)
    text_at(header, 672, "Fixture")
    return bytes(header) + b"".join(key.encode("ascii") + struct.pack("<i", len(rows)) + b"".join(rows) for key, rows in sections.items())


class ScenarioModelTests(unittest.TestCase):
    def test_variable_civilization_arrays_and_flags(self) -> None:
        civ = Civilization.from_record(Record(memoryview(race("Test")), "RACE"), 1, 1)
        self.assertEqual(civ.name, "Test")
        self.assertEqual(civ.city_names, ("First City", "Second City"))
        self.assertEqual(civ.great_leaders, ("General",))
        self.assertEqual(civ.scientific_leaders, ("Scientist",))
        self.assertEqual(civ.era_animations, (("forward.flc", "reverse.flc"),))
        self.assertEqual(civ.traits, ("Militaristic", "Expansionist", "Seafaring"))
        self.assertEqual(civ.starting_techs, (7, 8))
        self.assertEqual((civ.primary_color, civ.secondary_color, civ.leader_gender), (5, 6, 1))

    def test_difficulty_fields_and_human_cost_default(self) -> None:
        level = Difficulty.from_record(Record(memoryview(difficulty()), "DIFF"))
        self.assertEqual((level.name, level.content_citizens, level.ai_cost_factor, level.military_law), ("Regent", 1, 10, 14))
        self.assertEqual(level.human_cost_factor, 10)

    def test_variable_player_slot_arrays(self) -> None:
        player = PlayerSlot.from_record(Record(memoryview(slot(2, True)), "LEAD"))
        self.assertEqual(player.starting_units, ((3, 12),))
        self.assertEqual(player.starting_techs, (7, 8))
        self.assertEqual((player.civilization, player.cash, player.government), (2, 100, 3))
        self.assertTrue(player.human_allowed and player.skip_first_turn and player.start_embassies)

    def test_missing_rules_fall_back_and_human_slots_filter_choices(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            default = root / "default.biq"
            path = root / "scenario.biq"
            era = sized(bytearray(268))
            default.write_bytes(biq({"ERAS": [era], "RACE": [race("Barbarians"), race("One"), race("Two")], "DIFF": [difficulty()]}))
            path.write_bytes(biq({"GAME": [game((1, 2))], "LEAD": [slot(1, False), slot(-2, True)]}))
            draft = ScenarioDefinition.load(path, default, seed=42)
            self.assertEqual(draft.assigned_civilizations, (1, 2))
            self.assertEqual([civ.name for civ in draft.playable], ["Two"])
            self.assertEqual(draft.options.mod_paths, ("Custom", "Second"))
            self.assertEqual(draft.selected_civilization, "")
            with self.assertRaises(ValueError):
                draft.select("One", "Regent")
            with self.assertRaises(ValueError):
                draft.select("Two", "Invalid")
            draft.select("Two", "Regent")
            self.assertEqual((draft.selected_civilization, draft.selected_difficulty), ("Two", "Regent"))

    def test_rules_fallback_uses_its_encoding_without_inheriting_map_settings(self) -> None:
        fallback_map = bytearray(172)
        struct.pack_into("<i", fallback_map, 164, 17)
        defaults = Scenario.from_bytes(biq({
            "ERAS": [sized(bytearray(268))],
            "RACE": [race("Barbarians"), race("España")],
            "DIFF": [difficulty()],
            "WMAP": [sized(fallback_map)],
        }))
        scenario = Scenario.from_bytes(biq({"GAME": [game((1,))]}), "cp1251")

        draft = ScenarioDefinition.from_scenarios(Path("scenario.biq"), scenario, defaults, seed=42)

        self.assertEqual(draft.seed, 42)
        self.assertEqual([civ.name for civ in draft.playable], ["España"])

    def test_selected_biq_and_default_rules_detect_their_encodings_independently(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            default = root / "default.biq"
            path = root / "scenario.biq"
            level = bytearray(difficulty())
            level[4:68] = "Князь".encode("cp1251").ljust(64, b"\0")
            default.write_bytes(biq({"ERAS": [sized(bytearray(268))], "DIFF": [bytes(level)]}))
            path.write_bytes(biq({"RACE": [race("Barbarians"), race("España")],
                                  "GAME": [game((1,))]}))

            draft = ScenarioDefinition.load(path, default)
            self.assertEqual((draft.scenario.encoding, draft.defaults.encoding), ("cp1252", "cp1251"))
            self.assertEqual(draft.playable[0].name, "España")
            self.assertEqual(draft.difficulties[0].name, "Князь")
            self.assertEqual(Scenario.load(default, "cp1252").encoding, "cp1252")

    def test_invalid_array_counts_and_truncated_headers_are_rejected(self) -> None:
        data = bytearray(race("Test"))
        struct.pack_into("<i", data, 4, 999999)
        with self.assertRaises(ValueError):
            Civilization.from_record(Record(memoryview(data), "RACE"), 1, 1)
        with self.assertRaises(ValueError):
            Scenario.from_bytes(biq({}) + b"RAC")
        with self.assertRaises(ValueError):
            Record(memoryview(b"1234"), "TEST").integer(-1)

    def test_truncated_building_record_is_rejected(self) -> None:
        header = bytearray(736)
        header[:8] = b"BICXVER#"
        struct.pack_into("<i", header, 24, 12)
        data = bytes(header) + b"BLDG" + struct.pack("<i", 1) + bytes(271)
        with self.assertRaisesRegex(ValueError, "BLDG"):
            Scenario.from_bytes(data)

    def test_pedia_art_and_legacy_building_rows(self) -> None:
        icons = PediaIcons.parse("#RACE_TEST\nvictory.pcx\nportrait.pcx\n#ANIMNAME_PRTO_Test_ERAS_Ancient\nUnit Art\n#ICON_BLDG_Test\nSINGLE\n6\n#ICON_BLDG_Old\nSINGLE\nno row\n#UNITICON_PRTO_Test\n7\n")
        self.assertEqual(icons.leader_portraits["RACE_TEST"], "portrait.pcx")
        self.assertEqual(icons.unit_art("PRTO_Test").variations, {"ERAS_Ancient": "Unit Art"})
        self.assertEqual(icons.unit_art("PRTO_Test").default, "Unit Art")
        self.assertEqual(icons.building_row("BLDG_Test", 20), 6)
        self.assertEqual(icons.building_row("BLDG_Old", 20), 20)
        self.assertEqual(icons.unit_icons["PRTO_Test"], 7)


class WorldTests(unittest.TestCase):
    def make_world(self) -> WorldMap:
        header = bytearray(172)
        struct.pack_into("<i", header, 12, 2)
        struct.pack_into("<i", header, 32, 4)
        header[168] = 1
        tile = bytearray(49)
        tile[38] = 0x32
        tile[33] = 3
        tile[43] = 9
        struct.pack_into("<i", tile, 6, -1)
        struct.pack_into("<hh", tile, 20, 7, 12)
        return WorldMap.from_scenario(Scenario.from_bytes(biq({"WMAP": [sized(header)], "TILE": [sized(tile)] * 4})))

    def test_staggered_grid_wrapping_and_tile_flags(self) -> None:
        world = self.make_world()
        self.assertEqual([(tile.x, tile.y) for tile in world.tiles], [(0, 0), (2, 0), (1, 1), (3, 1)])
        tile = world.tiles[0]
        self.assertIs(world.tile_at(-2, 0), world.tiles[1])
        self.assertIsNone(world.tile_at(1, 0))
        self.assertIsNone(world.tile_at(0, -2))
        self.assertEqual((tile.base_terrain, tile.overlay_terrain, tile.resource), (2, 3, -1))
        self.assertEqual((tile.city, tile.colony), (7, 12))
        self.assertTrue(tile.overlays & Overlay.ROAD and tile.overlays & Overlay.RAILROAD)
        self.assertTrue(tile.bonus_grassland and tile.player_start)
        self.assertEqual(len(world.neighbors(tile)), 4)
        self.assertIs(replace(world, wrap_y=True).tile_at(0, -2), world.tiles[0])

    def test_city_variable_buildings_and_unit_names(self) -> None:
        data = bytearray(78)
        data[4:6] = b"\1\1"
        text_at(data, 6, "Test City")
        struct.pack_into("<4i", data, 30, 3, 2, 5, 9)
        struct.pack_into("<8i", data, 46, 100, 1, 4, 2, 0, 1, 2, 0)
        city = PlacedCity.from_record(Record(memoryview(sized(data)), "CITY"))
        self.assertEqual((city.name, city.buildings, city.culture, city.size), ("Test City", (5, 9), 100, 4))
        self.assertEqual(city.owner_kind, OwnerKind.PLAYER_SLOT)
        unit_data = bytearray(125)
        struct.pack_into("<7i", unit_data, 36, 2, 1, 3, 7, 1, 2, 0)
        text_at(unit_data, 64, "Named Unit")
        unit = PlacedUnit.from_record(Record(memoryview(sized(unit_data)), "UNIT"))
        self.assertEqual((unit.name, unit.prototype, unit.owner), ("Named Unit", 7, 3))

    def test_owner_mapping_distinguishes_tribes_slots_and_civilizations(self) -> None:
        self.assertEqual(resolve_owner(OwnerKind.BARBARIAN, 99, (2, 4), 5), 0)
        self.assertEqual(resolve_owner(OwnerKind.PLAYER_SLOT, 1, (2, 4), 5), 4)
        self.assertEqual(resolve_owner(OwnerKind.CIVILIZATION, 1, (2, 4), 5), 1)
        self.assertIsNone(resolve_owner(OwnerKind.NONE, 0, (), 5))
        with self.assertRaises(ValueError):
            resolve_owner(OwnerKind.PLAYER_SLOT, 2, (2, 4), 5)


@unittest.skipUnless(os.environ.get("OPENCIV3_TEST_MEDIA"), "Set OPENCIV3_TEST_MEDIA to test local Civ III scenarios")
class RealScenarioTests(unittest.TestCase):
    def test_rise_of_rome_map_and_playable_choices(self) -> None:
        root = Path(os.environ["OPENCIV3_TEST_MEDIA"]) / "Conquests"
        draft = ScenarioDefinition.load(root / "Scenarios/2 MP Rise of Rome.biq", root / "conquests.biq")
        self.assertEqual([civ.name for civ in draft.playable], ["Rome", "Macedon", "Persia", "Carthage"])
        self.assertEqual(len(draft.difficulties), 8)
        world = draft.world
        assert world is not None
        self.assertEqual((world.width, world.height, len(world.tiles), len(world.cities), len(world.units)), (140, 140, 9800, 77, 234))
        self.assertEqual(world.cities[0].name, "Roma")
        self.assertEqual((len(draft.rules.technologies), len(draft.rules.resources), len(draft.rules.terrains)),
                         (33, 18, 14))
        self.assertEqual(draft.rules.resources[0].name, "Horses")
        self.assertEqual(draft.rules.resources[0].prerequisite, 4)
        grassland = draft.rules.terrains[2]
        self.assertEqual((grassland.name, grassland.yields.food, grassland.movement_cost), ("Grassland", 2, 1))
        self.assertEqual(grassland.possible_resources, (0, 5, 15, 16))
        self.assertEqual(len(draft.rules.units), 35)
        self.assertEqual([level.base_hit_points for level in draft.rules.experience_levels], [2, 3, 4, 5])
        self.assertEqual([level.retreat_bonus for level in draft.rules.experience_levels], [34, 50, 58, 66])
        self.assertEqual(draft.rules.citizens[3].research, 3)
        self.assertEqual((draft.rules.worker_jobs[0].name, draft.rules.worker_jobs[0].turns_to_complete), ("Mine", 12))
        self.assertEqual(len(draft.rules.governments), 7)
        self.assertEqual(len(draft.rules.buildings), 25)
        palace = next(building for building in draft.rules.buildings if building.name == "Palace")
        self.assertEqual((palace.cost, palace.culture, palace.maintenance_cost), (10, 1, 0))
        self.assertEqual(len(draft.rules.global_rules), 1)
        global_rules = draft.rules.global_rules[0]
        self.assertEqual((global_rules.start_unit_type1, global_rules.start_unit_type2), (0, 1))
        self.assertTrue(all(len(government.relations) == 7 for government in draft.rules.governments))
        legions = [unit for unit in draft.rules.units if unit.name == "Legionary I"]
        # Distinct AI-strategy records share names; do not collapse prototype IDs.
        self.assertEqual(len(legions), 2)
        self.assertEqual((legions[0].attack, legions[0].defense, legions[0].hp_bonus), (4, 3, 1))
        self.assertEqual((legions[0].available_to, legions[0].upgrade_to, legions[0].required_resources),
                         ((1,), 27, (1,)))
