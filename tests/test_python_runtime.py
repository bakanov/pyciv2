import ast
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from openciv3.media import MediaCatalog, TextureSpec, case_insensitive_file
from openciv3.pcx import Pcx
from openciv3.runtime import initialize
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
            catalog = project / "GameModes/civ3"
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
            settings.set("locations", "useStandaloneMode", True)  # Legacy preference is ignored.
            media = MediaCatalog(project, settings)
            self.assertEqual(media.resolve("art/Test.pcx"), root / "Conquests/Art/test.pcx")
            media.mod_paths = ["Custom"]
            self.assertEqual(media.resolve("art/Test.pcx"), root / "Conquests/Scenarios/Custom/Art/test.pcx")
            media.mod_paths = []
            packaged = project / "Assets/Art/replacement.png"
            packaged.parent.mkdir(parents=True)
            packaged.touch()
            with self.assertRaises(FileNotFoundError):
                media.resolve("Art/replacement.png")

    def test_classic_installation_requires_shared_art_and_text(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = Path(__file__).resolve().parents[1] / 'C7'
            media = MediaCatalog(project, Settings(root / 'C7.ini'))
            for path in ('Art/ButtonsFINAL.PCX', 'Conquests/Conquests.BIQ'):
                original = root / path
                original.parent.mkdir(parents=True, exist_ok=True)
                original.touch()
            missing = media.missing_classic_files(root)
            self.assertEqual(missing, ('Text/PediaIcons.txt', 'Art/Terrain/FogOfWar.pcx', *media.base_terrain_paths()))
            self.assertFalse(media.classic_available(root))
            for path in missing:
                original = root / 'CIV3PTW' / path.upper()
                original.parent.mkdir(parents=True, exist_ok=True)
                original.touch()
            media.settings.set('locations', 'civ3InstallDir', str(root))
            self.assertTrue(media.classic_available())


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
            settings.set("locations", "SaveFolder", "CustomSaves")
            self.assertEqual(settings.save_folder, root / "CustomSaves")
            settings.save_folder.mkdir()
            saved = settings.save_folder / "game.json"
            saved.touch()
            settings.set("LastGame", "LatestSave", str(saved))
            self.assertEqual(settings.latest_save, "game.json")
            self.assertEqual(settings.latest_save_directory, settings.save_folder)

    def test_read_only_classic_saves_still_load_and_new_saves_use_writable_data(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            classic = root / "Classic/CONQUESTS/saves"
            classic.mkdir(parents=True)
            saved = classic / "legacy.sav"
            saved.touch()
            settings = Settings(root / "C7.ini", writable=root / "Profile")
            settings.set("locations", "civ3InstallDir", "Classic")
            self.assertEqual(settings.save_folder, classic)

            with patch("openciv3.settings.os.access", side_effect=lambda path, mode: path != classic):
                target = root / "Profile/Saves"
                self.assertEqual(settings.save_folder, target)
                self.assertEqual(settings.load_folder, classic)
                settings.set("LastGame", "LatestSave", str(saved))
                self.assertEqual(settings.load_folder, classic)
                self.assertEqual(settings.save_dialog_folder, target)
                target.mkdir(parents=True)
                settings.set("LastGame", "LatestSave", "")
                self.assertEqual(settings.load_folder, target)

    def test_read_only_ini_supplies_defaults_for_personal_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project, user = root / "Game", root / "Profile"
            project.mkdir()
            installed = project / "C7.ini"
            defaults = "[locations]\nciv3InstallDir = ../Classic\nSaveFolder = Saves\n[Audio]\nMusicVolume = 30\n"
            installed.write_text(defaults)

            with (patch("openciv3.runtime.access", return_value=False),
                  patch("openciv3.runtime.MediaCatalog"), patch("openciv3.runtime._runtime", None)):
                session = initialize(project, user)
                self.assertEqual(session.settings.path, user / "C7.ini")
                self.assertEqual(session.settings.civ3_root, root / "Classic")
                self.assertEqual(session.settings.save_folder, project / "Saves")
                self.assertEqual(session.settings.integer("Audio", "MusicVolume", 100), 30)
                session.settings.set("locations", "SaveFolder", "PersonalSaves")
                session.settings.set("Preferences", "PromptForResearch", False)
                session.settings.save()

                restarted = initialize(project, user).settings
                self.assertEqual(restarted.save_folder, user / "PersonalSaves")
                self.assertEqual(restarted.civ3_root, root / "Classic")
                self.assertFalse(restarted.boolean("Preferences", "PromptForResearch", True))
                self.assertNotIn("MusicVolume", restarted.path.read_text())
                self.assertEqual(installed.read_text(), defaults)


class RuntimeDependencyTests(unittest.TestCase):
    def test_gameplay_packages_have_no_godot_imports(self) -> None:
        project = Path(__file__).resolve().parents[1] / "C7"
        packages = ("openciv3", "civ", "civ3_ai", "civ3_console", "strategy")
        frontend = {"py4godot", "Audio", "GlobalSingleton", "LogManager", "Map", "PythonGame", "Textures", "UIElements"}
        for package in packages:
            for path in (project / package).rglob("*.py"):
                for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
                    if isinstance(node, ast.Import):
                        imports = [alias.name for alias in node.names]
                    elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module is not None:
                        imports = [node.module]
                    else:
                        continue
                    for module in imports:
                        self.assertNotIn(module.split(".")[0], frontend, f"{path}:{node.lineno} imports {module}")

    def test_shared_project_does_not_launch_from_the_legacy_source_tree(self) -> None:
        project = Path(__file__).resolve().parents[1] / "C7"
        self.assertFalse((project / "project.godot").exists())
        self.assertFalse((project / "export_presets.cfg").exists())
        config = (project / "native_standalone/project.godot").read_text(encoding="utf-8")
        self.assertIn('run/main_scene="res://native/native_shell.tscn"', config)
        self.assertNotIn("[autoload]", config)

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
        config = (project / "legacy-config/project.godot.txt").read_text()
        self.assertNotIn("[dotnet]", config)
        self.assertNotIn("[mono]", config)
        self.assertNotIn('GlobalSingleton.cs', config)
        self.assertNotIn('LogManager.cs', config)
