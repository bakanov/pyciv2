from concurrent.futures import Future
from threading import Thread
from openciv3.new_game import PlayerSelection, generate_new_game
from openciv3.quick_start import QuickStartDraft
from openciv3.world_generation import WorldSettings
from openciv3.settings import Settings

from pathlib import Path

from py4godot.classes import gdclass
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
class PlayerDraft(Node):
    _setup: QuickStartDraft | None
    _result: Future[GameState] | None
    _selection: PlayerSelection
    _opponents: list[str]
    _remember: bool
    _draft: ScenarioDefinition
    _media: MediaCatalog
    _portraits: dict[str, Texture2D]

    def OpenDraft(self) -> str:
        try:
            runtime = services()
            self._setup = runtime.pending_setup
            if self._setup is None:
                raise ValueError('Choose a world before selecting players')
            self._draft = self._setup.definition
            count = max(0, self._setup.world.size.civilization_count - 1)
            self._opponents = (list(self._setup.players.opponents) + ['Random'] * count)[:count]
            self._result = None
            self._remember = False
            encoding = runtime.settings.scenario_encoding
            self._media = MediaCatalog(runtime.project, runtime.settings)
            self._media.mod_paths = list(self._draft.options.mod_paths)
            self._portraits = {}
            icons = PediaIcons.load_layers(self._media.resolve_all('Text/PediaIcons.txt', required=False), encoding)
            for civ in self._draft.civilizations:
                portrait = icons.leader_portraits.get(civ.civilopedia_entry.upper())
                if portrait:
                    self._draft.portrait_paths.setdefault(civ.name, portrait)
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
            if not path:
                raise ValueError(f"No leader portrait in PediaIcons.txt for {name}")
            spec = TextureSpec(path, crop_region("leader", 0), shadows=False,
                               transparent=frozenset((255,)))
            self._portraits[name] = load_descriptor(spec, self._media)
        return self._portraits[name]

    def PreferredCivilization(self) -> str:
        assert self._setup is not None
        return self._setup.players.civilization

    def PreferredDifficulty(self) -> str:
        assert self._setup is not None
        return self._setup.players.difficulty

    def Domination(self) -> bool:
        assert self._setup is not None
        return bool((self._setup.players.victory_flags or 0) & 1)

    def Conquest(self) -> bool:
        assert self._setup is not None
        return bool((self._setup.players.victory_flags or 0) & 8)

    def OpponentCount(self) -> int:
        return len(self._opponents)

    def OpponentName(self, index: int) -> str:
        return self._opponents[index]

    def SetOpponent(self, index: int, name: str) -> None:
        self._opponents[index] = name

    def Generate(self, civilization: str, difficulty: str, domination: bool, conquest: bool, remember: bool) -> None:
        if self._result is not None:
            return
        assert self._setup is not None
        flags = self._draft.options.victory_flags & ~9
        flags |= (1 if domination else 0) | (8 if conquest else 0)
        self._selection = PlayerSelection(civilization, difficulty, tuple(self._opponents), flags)
        self._remember = remember
        self._result = Future()
        Thread(target=_generate, args=(self._result, self._draft, self._setup.world, self._selection),
               daemon=True, name='OpenCiv3 custom world').start()

    def _process(self, delta: float) -> None:
        if not hasattr(self, '_result') or self._result is None or not self._result.done():
            return
        result, self._result = self._result, None
        try:
            game = result.result()
        except Exception as error:
            self.get_parent().call('show_error', str(error))
            return
        runtime = services()
        runtime.stage_generated_game(game)
        set_scenario_media(game.scenario.options.mod_paths)
        if self._remember:
            assert self._setup is not None
            _persist(runtime.settings, self._setup.world, self._selection)
        runtime.pending_setup = None
        self.get_parent().call('enter_game')


def _generate(result: Future[GameState], definition: ScenarioDefinition,
              world: WorldSettings, selection: PlayerSelection) -> None:
    result.set_running_or_notify_cancel()
    try:
        result.set_result(generate_new_game(definition, world, selection))
    except Exception as error:
        result.set_exception(error)


def _persist(settings: Settings, world: WorldSettings, players: PlayerSelection) -> None:
    values = {'WorldSize': world.size.name, 'Landform': world.landform.value,
              'OceanCoverage': 'Percent_' + str(world.ocean_percent), 'Climate': world.climate.value,
              'Temperature': world.temperature.value, 'Age': 'Billion_' + str(int(world.age)),
              'BarbarianActivity': ('None', 'Sedentary', 'Roaming', 'Restless', 'Raging')[world.barbarian_activity + 1],
              'Civilization': players.civilization, 'Difficulty': players.difficulty,
              'Opponents': '|'.join(players.opponents)}
    for key, value in values.items():
        settings.set('LastGame', key, value)
    settings.set('Rules', 'AllowDominationVictory', bool((players.victory_flags or 0) & 1))
    settings.set('Rules', 'AllowConquestVictory', bool((players.victory_flags or 0) & 8))
    settings.save()
