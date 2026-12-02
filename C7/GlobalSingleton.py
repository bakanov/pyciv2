from gc import collect
import json
from pathlib import Path
from random import Random

from py4godot.classes import gdclass
from py4godot.classes.core import Callable
from py4godot.classes.Node import Node
from py4godot.classes.ProjectSettings import ProjectSettings

from openciv3.civ3_paths import case_insensitive_file
from openciv3.godot_media import clear_textures, set_scenario_media
from openciv3.legacy_import import load_legacy_game
from openciv3.legacy_json_save import load_legacy_json, repair_legacy_building_icons
from openciv3.runtime import initialize, services
from openciv3.savegame import load
from openciv3.turn_controller import TurnController


@gdclass
class GlobalSingleton(Node):
    def _ready(self) -> None:
        settings = ProjectSettings.instance()
        initialize(Path(str(settings.globalize_path("res://"))),
                   Path(str(settings.globalize_path("user://"))))
        self.get_tree().connect('scene_changed', Callable.create(self, 'collect_scene_resources'))

    def collect_scene_resources(self) -> None:
        # RefCounted wrappers can form Python cycles through their signal objects.
        # Godot has freed the previous scene by the time scene_changed is emitted.
        collect()

    def ResetLoadGameFields(self) -> None:
        runtime = services()
        if runtime.pending_game is not None or runtime.media.mod_paths:
            set_scenario_media(())
            audio = self.get_node_or_null("/root/GlobalAudioManager")
            if audio is not None:
                audio.call("reload_catalog")
        runtime.load_path = ""
        runtime.pending_game = None
        runtime.set_observer_mode(False)
        runtime.pending_controller = None
        runtime.dawn_game = None
        runtime.pending_setup = None

    def LoadSavedGame(self, path: str) -> str:
        if not self.ClassicMediaAvailable():
            return 'Select Civilization III media before loading a saved game.'
        source = Path(path)
        runtime = services()
        try:
            if source.suffix.lower() == '.c7py':
                controller = load(source)
            elif source.suffix.lower() in ('.json', '.zip'):
                encoding = runtime.settings.scenario_encoding or 'cp1252'
                game = load_legacy_json(source, encoding=encoding, civ3_root=runtime.settings.civ3_root)
                repair_legacy_building_icons(game, runtime.media)
                controller = TurnController(game, Random(game.seed))
            elif source.suffix.lower() == '.sav':
                root = runtime.settings.civ3_root
                if root is None:
                    return 'Select Civilization III media before loading a Conquests save.'
                default_biq = case_insensitive_file(root, 'Conquests/conquests.biq')
                if default_biq is None:
                    return 'Could not find Conquests/conquests.biq for save rules.'
                encoding = runtime.settings.scenario_encoding or 'cp1252'
                game = load_legacy_game(source, default_biq, encoding=encoding)
                controller = TurnController(game, Random(game.seed))
                controller.advance()
            else:
                return 'Choose an OpenCiv3 .c7py, .json or .zip game, or a Civilization III Conquests .sav file.'
        except Exception as error:
            return f'Could not load this game: {error}'
        runtime.pending_game = controller.game
        runtime.pending_controller = controller
        runtime.dawn_game = None
        runtime.load_path = path
        set_scenario_media(controller.game.scenario.options.mod_paths)
        return ''

    def SetLoadPath(self, path: str) -> None:
        services().load_path = path

    def ScenarioDirectory(self) -> str:
        runtime = services()
        return str(runtime.settings.scenario_directory or runtime.project)

    def ClassicMediaAvailable(self) -> bool:
        return services().media.classic_available()

    def SetClassicMediaDirectory(self, path: str) -> str:
        runtime = services()
        directory = Path(path)
        missing = runtime.media.missing_classic_files(directory)
        if missing:
            return ('Choose the top-level Civilization III Conquests or Complete installation directory.\n\n'
                    'Required files missing from this directory\n' + '\n'.join(missing))
        runtime.settings.set("locations", "civ3InstallDir", str(directory.resolve()))
        runtime.settings.save()
        clear_textures()
        audio = self.get_node_or_null("/root/GlobalAudioManager")
        if audio is not None:
            audio.call("reload_catalog")
        return ''

    def LatestSaveDirectory(self) -> str:
        return str(services().settings.load_folder)

    def LatestSaveName(self) -> str:
        return services().settings.latest_save

    def GetAudioCatalog(self) -> str:
        return json.dumps(services().media.audio)

    def ResolveAudioFile(self, path: str) -> str:
        try:
            return str(services().media.resolve(path))
        except FileNotFoundError:
            return ""

    def GetResearchPrompt(self) -> bool:
        return services().settings.boolean("Preferences", "PromptForResearch", True)

    def SetResearchPrompt(self, enabled: bool) -> None:
        settings = services().settings
        settings.set("Preferences", "PromptForResearch", enabled)
        settings.save()

    def GetAutosaveCount(self) -> int:
        return services().settings.autosave_turns

    def DefaultAutosaveCount(self) -> int:
        return 5

    def SaveAutosaveCount(self, value: int) -> int:
        settings = services().settings
        settings.set("Preferences", "AutosaveTurns", max(0, min(99, value)))
        settings.save()
        return settings.autosave_turns

    def ReadAudioVolume(self, key: str) -> int:
        return services().settings.integer("Audio", key, 100)

    def SaveAudioVolume(self, key: str, value: int) -> None:
        settings = services().settings
        settings.set("Audio", key, max(0, min(100, value)))
        settings.save()

    def _exit_tree(self) -> None:
        tree = self.get_tree()
        callback = Callable.create(self, 'collect_scene_resources')
        if tree.is_connected('scene_changed', callback):
            tree.disconnect('scene_changed', callback)
        clear_textures()
        collect()
