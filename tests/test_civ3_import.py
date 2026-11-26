import unittest

from openciv3.atlas import crop_region
from openciv3.blast import decompress
from openciv3.sprites import building_sprite, resource_sprite


class DecoderTests(unittest.TestCase):
    def test_concatenated_streams_reset_dictionary_and_alignment(self) -> None:
        sample = bytes.fromhex("00048224258f807f")
        self.assertEqual(decompress(sample * 2), b"AIAIAIAIAIAIA" * 2)

    def test_truncated_stream(self) -> None:
        with self.assertRaises(ValueError):
            decompress(bytes.fromhex("0004822425"))

    def test_invalid_headers(self) -> None:
        for sample in (b"", b"\x02\x04", b"\x00\x03", b"\x00\x07"):
            with self.subTest(sample=sample), self.assertRaises(ValueError):
                decompress(sample)


class SpriteTests(unittest.TestCase):
    def test_evolution_wood_and_timber(self) -> None:
        self.assertEqual(resource_sprite(24)["crop_region"], (0, 200, 50, 50))
        self.assertEqual(resource_sprite(25)["crop_region"], (50, 200, 50, 50))

    def test_small_resource_sheet(self) -> None:
        self.assertEqual(resource_sprite(8, small=True)["crop_region"], (0, 0, 22, 22))
        with self.assertRaises(ValueError):
            resource_sprite(7, small=True)

    def test_building_row_spacing(self) -> None:
        self.assertEqual(building_sprite(2, small=True)["crop_region"], (33, 99, 32, 32))
        self.assertEqual(building_sprite(2)["crop_region"], (33, 115, 50, 40))

    def test_terrain_and_unit_sheet_row_boundaries(self) -> None:
        self.assertEqual(crop_region("terrain", 9), (0, 64, 128, 64))
        self.assertEqual(crop_region("unit", 14), (1, 34, 32, 32))

    def test_era_and_mood_sprites(self) -> None:
        self.assertEqual(crop_region("city", 2, 1), (332, 95, 166, 95))
        self.assertEqual(crop_region("leader", 0, 2), (230, 115, 115, 115))
        self.assertEqual(crop_region("advisor", 0, 2, "Sad"), (301, 340, 149, 110))
        self.assertEqual(crop_region("citizen", 0, 2, "Unhappy"), (1, 551, 48, 48))
        self.assertEqual(crop_region("citizen", 2, 3, "specialist"), (151, 851, 48, 48))

    def test_hilly_southeast_border(self) -> None:
        self.assertEqual(crop_region("border", 1, 0, "SOUTHEAST"), (128, 216, 128, 72))
