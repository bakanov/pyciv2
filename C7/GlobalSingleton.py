from pathlib import Path
from random import Random
import json

from py4godot.classes import gdclass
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

    def ResetLoadGameFields(self) -> None:
        runtime = services()
        if runtime.pending_game is not None or runtime.media.mod_paths:
            set_scenario_media(())
            audio = self.get_node_or_null("/root/GlobalAudioManager")
            if audio is not None:
                audio.call("reload_catalog")
        runtime.load_path = ""
        runtime.pending_game = None
        runtime.pending_controller = None
        runtime.pending_setup = None

    def LoadSavedGame(self, path: str) -> str:
        source = Path(path)
        runtime = services()
        try:
            if source.suffix.lower() == '.c7py':
                controller = load(source)
            elif source.suffix.lower() in ('.json', '.zip'):
                encoding = runtime.settings.get('locations', 'scenarioEncoding', 'cp1252')
                game = load_legacy_json(source, encoding=encoding)
                repair_legacy_building_icons(game, runtime.media)
                controller = TurnController(game, Random(game.seed))
            elif source.suffix.lower() == '.sav':
                root = runtime.settings.civ3_root
                if not self.CanLoadConquestsSave() or root is None:
                    return 'Select Civilization III media before loading a Conquests save.'
                default_biq = case_insensitive_file(root, 'Conquests/conquests.biq')
                if default_biq is None:
                    return 'Could not find Conquests/conquests.biq for save rules.'
                encoding = runtime.settings.get('locations', 'scenarioEncoding', 'cp1252')
                game = load_legacy_game(source, default_biq, encoding=encoding)
                controller = TurnController(game, Random(game.seed))
                controller.advance()
            else:
                return 'Choose an OpenCiv3 .c7py, .json or .zip game, or a Civilization III Conquests .sav file.'
        except Exception as error:
            return f'Could not load this game: {error}'
        runtime.pending_game = controller.game
        runtime.pending_controller = controller
        runtime.load_path = path
        set_scenario_media(controller.game.scenario.options.mod_paths)
        return ''

    def CanLoadConquestsSave(self) -> bool:
        return not self.UsesStandaloneMedia() and self.ClassicMediaAvailable()

    def SetLoadPath(self, path: str) -> None:
        services().load_path = path

    def ScenarioDirectory(self) -> str:
        runtime = services()
        return str(runtime.settings.scenario_directory or runtime.project)

    def UsesStandaloneMedia(self) -> bool:
        return services().settings.standalone

    def ClassicMediaAvailable(self) -> bool:
        return services().media.classic_available()

    def StandaloneMediaAvailable(self) -> bool:
        return services().media.standalone_available()

    def ActivateStandaloneMedia(self) -> None:
        self.set_standalone(True)

    def ToggleStandaloneMode(self) -> None:
        self.set_standalone(not services().settings.standalone)

    def set_standalone(self, enabled: bool) -> None:
        runtime = services()
        runtime.settings.set("locations", "useStandaloneMode", enabled)
        runtime.settings.save()
        runtime.media.reload()
        clear_textures()
        audio = self.get_node_or_null("/root/GlobalAudioManager")
        if audio is not None:
            audio.call("reload_catalog")

    def SetClassicMediaDirectory(self, path: str) -> bool:
        runtime = services()
        if not runtime.media.classic_available(Path(path)):
            return False
        runtime.settings.set("locations", "civ3InstallDir", path)
        self.set_standalone(False)
        return True

    def LatestSaveDirectory(self) -> str:
        return str(services().settings.latest_save_directory)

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
        clear_textures()
