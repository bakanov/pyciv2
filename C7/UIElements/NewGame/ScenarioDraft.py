from concurrent.futures import Future
from dataclasses import replace
from pathlib import Path
from random import SystemRandom
from threading import Thread

from py4godot.classes import gdclass
from py4godot.classes.ImageTexture import ImageTexture
from py4godot.classes.Node import Node
from py4godot.classes.Texture2D import Texture2D
from openciv3.atlas import crop_region
from openciv3.godot_media import set_scenario_media, load_descriptor
from openciv3.media import MediaCatalog, TextureSpec, case_insensitive_file
from openciv3.pedia import PediaIcons
from openciv3.runtime import services
from openciv3.scenario_model import ScenarioDefinition
from openciv3.game_state import GameState


@gdclass
class ScenarioDraft(Node):
    _draft: ScenarioDefinition
    _media: MediaCatalog
    _portraits: dict[str, Texture2D]
    _result: Future[GameState] | None = None

    def OpenDraft(self) -> str:
        try:
            runtime = services()
            root = runtime.settings.civ3_root
            if root is None:
                raise ValueError("Configure the Civilization III media directory before loading a scenario")
            default_path = case_insensitive_file(root, "Conquests/conquests.biq")
            if default_path is None:
                raise FileNotFoundError("Could not find Conquests/conquests.biq for default scenario rules")
            encoding = runtime.settings.scenario_encoding
            self._draft = ScenarioDefinition.load(
                Path(runtime.load_path), default_path, seed=SystemRandom().getrandbits(31), encoding=encoding,
            )
            self._media = MediaCatalog(runtime.project, runtime.settings)
            self._media.mod_paths = list(self._draft.options.mod_paths)
            self._portraits = {}
            icons = PediaIcons.load_layers(self._media.resolve_all("Text/PediaIcons.txt", required=False), encoding)
            self._draft.portrait_paths = {
                civ.name: icons.leader_portraits[civ.civilopedia_entry.upper()]
                for civ in self._draft.civilizations
                if civ.civilopedia_entry.upper() in icons.leader_portraits
            }
            return ""
        except (OSError, ValueError, LookupError) as error:
            return str(error)

    def _exit_tree(self) -> None:
        if hasattr(self, '_portraits'):
            self._portraits.clear()

    def PlayableCount(self) -> int:
        return len(self._draft.playable)

    def CivilizationCount(self) -> int:
        return len(self._draft.civilizations)

    def CivilizationName(self, index: int) -> str:
        return self._draft.playable[index].name

    def LeaderName(self, index: int) -> str:
        return self._draft.playable[index].leader

    def CivilizationNoun(self, index: int) -> str:
        return self._draft.playable[index].noun

    def Traits(self, index: int) -> str:
        return ", ".join(self._draft.playable[index].traits)

    def DifficultyCount(self) -> int:
        return len(self._draft.difficulties)

    def DifficultyName(self, index: int) -> str:
        return self._draft.difficulties[index].name

    def LeaderPortrait(self, name: str) -> Texture2D:
        if name not in self._portraits:
            path = self._draft.portrait_paths.get(name)
            portrait = None
            if path:
                spec = TextureSpec(path, crop_region("leader", 0), shadows=False,
                                   transparent=frozenset((255,)))
                try:
                    portrait = load_descriptor(spec, self._media)
                except FileNotFoundError:
                    pass
            self._portraits[name] = portrait if portrait is not None else ImageTexture.new()
        return self._portraits[name]

    def CommitDraft(self, civilization: str, difficulty: str) -> str:
        try:
            draft = replace(self._draft)
            draft.select(civilization, difficulty)
            game = GameState.from_scenario(draft)
        except ValueError as error:
            return str(error)
        self._publish(game)
        return ""

    def GenerateScenario(self, civilization: str, difficulty: str) -> str:
        if self._result is not None:
            return 'Scenario setup is already running'
        draft = replace(self._draft)
        try:
            draft.select(civilization, difficulty)
        except ValueError as error:
            return str(error)
        self._result = Future()
        Thread(target=_initialize_scenario, args=(self._result, draft),
               daemon=True, name='OpenCiv3 scenario setup').start()
        return ''

    def _process(self, delta: float) -> None:
        if self._result is None or not self._result.done():
            return
        result, self._result = self._result, None
        try:
            game = result.result()
        except Exception as error:
            self.get_parent().call('show_error', str(error))
            return
        self._publish(game)
        self.get_parent().call('enter_game')

    def _publish(self, game: GameState) -> None:
        runtime = services()
        runtime.pending_game = game
        runtime.pending_controller = None
        runtime.dawn_game = None
        set_scenario_media(game.scenario.options.mod_paths)


def _initialize_scenario(result: Future[GameState], draft: ScenarioDefinition) -> None:
    try:
        result.set_result(GameState.from_scenario(draft))
    except Exception as error:
        result.set_exception(error)
