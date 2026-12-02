"""Process-local game services, initialized by the Python Godot autoload."""
from collections import deque
from dataclasses import dataclass, field
from os import W_OK, access
from pathlib import Path
from tempfile import TemporaryFile
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .quick_start import QuickStartDraft

from .media import MediaCatalog
from .settings import Settings
from .game_state import GameState
from .turn_controller import TurnController
from .unit_animation import AnimationReplay, UnitMoveReplay
from .visibility import TileKnowledge
from .world import WorldMap


@dataclass
class Runtime:
    project: Path
    settings: Settings
    media: MediaCatalog
    writable: Path
    pending_setup: "QuickStartDraft | None" = None
    load_path: str = ""
    pending_game: GameState | None = None
    pending_controller: TurnController | None = None
    dawn_game: GameState | None = None
    animation_replays: deque[AnimationReplay] = field(default_factory=deque)
    ai_move_replays: dict[int, UnitMoveReplay] = field(default_factory=dict)
    _observer_knowledge: tuple[WorldMap, TileKnowledge] | None = None

    @property
    def observer_mode(self) -> bool:
        return self.pending_game is not None and self.pending_game.observer_mode

    def set_observer_mode(self, enabled: bool) -> None:
        if self.pending_game is not None:
            self.pending_game.observer_mode = enabled
        self._observer_knowledge = None

    def map_knowledge(self, game: GameState) -> TileKnowledge:
        if not game.observer_mode:
            return game.visibility[game.human_player]
        cached = self._observer_knowledge
        world = game.world
        if cached is not None and cached[0] is world:
            return cached[1]
        tiles = {(tile.x, tile.y): tile for tile in world.tiles}
        points = set(tiles)
        knowledge = TileKnowledge(known=points, visible=points,
            known_overlays={point: tile.overlays for point, tile in tiles.items()},
            known_ruins={point for point, tile in tiles.items() if tile.ruin > 0},
            known_terrain={point: tile.overlay_terrain for point, tile in tiles.items()})
        self._observer_knowledge = world, knowledge
        return knowledge

    def stage_generated_game(self, game: GameState) -> None:
        self.pending_game = game
        self.pending_controller = None
        self.load_path = ''
        self.dawn_game = game


_runtime: Runtime | None = None


def initialize(project: Path, user: Path) -> Runtime:
    global _runtime
    writable = project
    try:
        with TemporaryFile(dir=project):
            pass
    except OSError:
        writable = user
        writable.mkdir(parents=True, exist_ok=True)
    installed = project / "C7.ini"
    if writable != project or (installed.exists() and (not installed.is_file() or not access(installed, W_OK))):
        settings = Settings(user / "C7.ini", writable=writable, defaults=installed)
    else:
        settings = Settings(installed, writable=writable)
    _runtime = Runtime(project, settings, MediaCatalog(project, settings), writable)
    return _runtime


def services() -> Runtime:
    if _runtime is None:
        raise RuntimeError("Game services have not been initialized")
    return _runtime
