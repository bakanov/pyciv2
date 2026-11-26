from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from openciv3.media import MediaCatalog, TextureSpec, case_insensitive_file, merge_patch
from openciv3.pcx import Pcx
from openciv3.settings import Settings


def pcx_bytes(width: int, height: int, stride: int, pixels: bytes) -> bytes:
    header = bytearray(128)
    header[:4] = bytes((10, 5, 1, 8))
    struct.pack_into("<4H", header, 4, 0, 0, width - 1, height - 1)
    header[65] = 1
    struct.pack_into("<H", header, 66, stride)
    encoded = b"".join(bytes((0xC1, p)) if p >= 192 else bytes((p,)) for p in pixels)
    palette = b"".join(bytes((i, i, i)) for i in range(256))
    return bytes(header) + encoded + b"\x0c" + palette


class PcxTests(unittest.TestCase):
    def test_civ3_location_prefers_settings_then_environment_then_steam(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict("os.environ", {}, clear=True):
            home = Path(directory)
            steam = home / ".local/share/Steam/steamapps/common/Sid Meier's Civilization III Complete"
            (steam / "CONQUESTS/Conquests").mkdir(parents=True)
            (steam / "CONQUESTS/Conquests.biq").touch()
            settings = Settings(home / "C7.ini")
            with patch("pathlib.Path.home", return_value=home):
                self.assertEqual(settings.civ3_root, steam)
                self.assertEqual(settings.scenario_directory, steam / "CONQUESTS/Conquests")
                with patch.dict("os.environ", {"CIV3_HOME": "$INSTALL/game", "INSTALL": directory}):
                    self.assertEqual(settings.civ3_root, home / "game")
                    settings.set("locations", "civ3InstallDir", "configured")
                    self.assertEqual(settings.civ3_root, home / "configured")

    def test_scanline_padding_is_removed(self) -> None:
        image = Pcx.decode(pcx_bytes(3, 2, 6, bytes((1, 2, 255, 9, 9, 9, 4, 5, 6, 9, 9, 9))))
        self.assertEqual(image.indices, bytes((1, 2, 255, 4, 5, 6)))
        width, height, rgba = image.rgba((1, 0, 2, 2), shadows=False)
        self.assertEqual((width, height), (2, 2))
        self.assertEqual(rgba, bytes((2, 2, 2, 255, 255, 255, 255, 0, 5, 5, 5, 255, 6, 6, 6, 255)))

    def test_shadow_palette_and_custom_transparency(self) -> None:
        image = Pcx.decode(pcx_bytes(3, 1, 4, bytes((240, 254, 255, 0))))
        self.assertEqual(image.rgba()[2], bytes((0, 0, 0, 240, 0, 0, 0, 16, 0, 0, 0, 0)))
        self.assertEqual(image.rgba(shadows=False, transparent=frozenset((240,)))[2][:4], bytes((240, 240, 240, 0)))

    def test_separate_alpha_and_row_offset(self) -> None:
        image = Pcx.decode(pcx_bytes(1, 2, 2, bytes((7, 0, 8, 0))))
        alpha = Pcx.decode(pcx_bytes(1, 1, 2, bytes((60, 0))))
        self.assertEqual(image.rgba((0, 1, 1, 1), alpha=alpha, alpha_row_offset=1)[2], bytes((8, 8, 8, 60)))
        self.assertEqual(image.rgba((0, 0, 1, 1), pure_alpha=True)[2], bytes((0, 0, 0, 248)))

    def test_truncated_data_and_out_of_bounds_crops(self) -> None:
        valid = pcx_bytes(2, 1, 2, b"\1\2")
        with self.assertRaises(ValueError):
            Pcx.decode(valid[:129] + valid[-769:])
        with self.assertRaises(ValueError):
            Pcx.decode(valid).rgba((1, 0, 2, 1))
        with self.assertRaises(ValueError):
            Pcx.decode(valid[:128] + b"\xc3\x01" + valid[-769:])


class CatalogTests(unittest.TestCase):
    def test_patch_preserves_crop_replaces_arrays_and_deletes_null(self) -> None:
        base = {"icon": {"path": "old.pcx", "crop_region": [1, 2, 3, 4]}, "gone": True}
        merged = merge_patch(base, {"icon": {"path": "new.png"}, "gone": None})
        self.assertEqual(merged, {"icon": {"path": "new.png", "crop_region": [1, 2, 3, 4]}})
        self.assertEqual(base["gone"], True)
        self.assertEqual(merge_patch([1, 2], [3]), [3])

    def test_texture_descriptor_preserves_alpha_options(self) -> None:
        value = TextureSpec.parse({"path": "base.pcx", "alpha": "alpha.pcx", "alpha_row_offset": 48,
                                  "transparent_color_indexes": [], "shadows": False})
        self.assertEqual(value.alpha_path, "alpha.pcx")
        self.assertEqual(value.alpha_row_offset, 48)
        self.assertEqual(value.transparent, frozenset())
        self.assertFalse(value.shadows)

    def test_case_insensitive_lookup_and_parent_segments(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "Art").mkdir()
            (root / "Art/Buttons.PCX").touch()
            self.assertEqual(case_insensitive_file(root, "art\\..\\ART/buttons.pcx"), root / "Art/Buttons.PCX")
            self.assertIsNone(case_insensitive_file(root, "missing.pcx"))

    def test_media_search_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            for mode in ("civ3", "standalone"):
                catalog = project / "GameModes" / mode
                catalog.mkdir(parents=True)
                for name in ("textures", "audio"):
                    (catalog / (name + ".json")).write_text("{}")
            root = project / "Classic"
            for prefix in ("", "Conquests", "civ3PTW", "Conquests/Scenarios/Custom"):
                path = root / prefix / "Art/test.pcx"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            settings = Settings(project / "C7.ini")
            settings.set("locations", "civ3InstallDir", str(root))
            media = MediaCatalog(project, settings)
            self.assertEqual(media.resolve("art/Test.pcx"), root / "Conquests/Art/test.pcx")
            media.mod_paths = ["Custom"]
            self.assertEqual(media.resolve("art/Test.pcx"), root / "Conquests/Scenarios/Custom/Art/test.pcx")
            media.mod_paths = []
            settings.set("locations", "useStandaloneMode", True)
            with self.assertRaises(FileNotFoundError):
                media.resolve("Art/test.pcx")
            packaged = project / "Assets/Art/test.pcx"
            packaged.parent.mkdir(parents=True)
            packaged.touch()
            self.assertEqual(media.resolve("Art/test.pcx"), packaged)


class SettingsTests(unittest.TestCase):
    def test_roundtrip_preserves_other_keys_and_percent_paths(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "C7.ini"
            path.write_text("\ufeff[LastGame]\nLatestSave = 50% complete.json\n[Preferences]\nAutosaveTurns = junk\n")
            settings = Settings(path)
            self.assertEqual(settings.autosave_turns, 5)
            settings.set("Preferences", "PromptForResearch", False)
            settings.set("Preferences", "AutosaveTurns", 200)
            settings.save()
            loaded = Settings(path)
            self.assertEqual(loaded.autosave_turns, 99)
            self.assertFalse(loaded.boolean("Preferences", "PromptForResearch", True))
            self.assertEqual(loaded.latest_save, "50% complete.json")

    def test_save_folder_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = Settings(root / "C7.ini")
            with patch.dict("os.environ", {"CIV3_HOME": "", "HOME": directory, "XDG_DATA_HOME": directory}):
                self.assertEqual(settings.save_folder, root / "Saves")
            settings.set("locations", "civ3InstallDir", "Classic")
            self.assertEqual(settings.save_folder, root / "Classic/Conquests/Saves")
            settings.set("locations", "useStandaloneMode", True)
            self.assertEqual(settings.save_folder, root / "Saves")
            settings.set("locations", "SaveFolder", "CustomSaves")
            self.assertEqual(settings.save_folder, root / "CustomSaves")
            settings.save_folder.mkdir()
            saved = settings.save_folder / "game.json"
            saved.touch()
            settings.set("LastGame", "LatestSave", str(saved))
            self.assertEqual(settings.latest_save, "game.json")
            self.assertEqual(settings.latest_save_directory, settings.save_folder)


class RuntimeDependencyTests(unittest.TestCase):
    def test_main_menu_resource_closure_contains_no_csharp(self) -> None:
        import re
        project = Path(__file__).resolve().parents[1] / "C7"
        pending = [project / "UIElements/MainMenu/main_menu.tscn", project / "Audio/AudioManager.tscn"]
        visited: set[Path] = set()
        while pending:
            path = pending.pop()
            if path in visited:
                continue
            visited.add(path)
            for resource in re.findall(r'path="res://([^\"]+)"', path.read_text()):
                self.assertFalse(resource.endswith(".cs"), f"{path} still loads {resource}")
                if resource.endswith((".tscn", ".tres")):
                    pending.append(project / resource)
        config = (project / "project.godot").read_text()
        self.assertNotIn("[dotnet]", config)
        self.assertNotIn("[mono]", config)
        self.assertNotIn('GlobalSingleton.cs', config)
        self.assertNotIn('LogManager.cs', config)
