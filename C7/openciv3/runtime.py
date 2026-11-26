"""Process-local game services, initialized by the Python Godot autoload."""
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .quick_start import QuickStartDraft

from .media import MediaCatalog
from .settings import Settings
from .game_state import GameState
from .turn_controller import TurnController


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

    @property
    def text_encoding(self) -> str:
        if self.pending_game is not None:
            return self.pending_game.scenario.scenario.encoding
        return self.settings.get('locations', 'scenarioEncoding', 'cp1252')


_runtime: Runtime | None = None


def initialize(project: Path, user: Path) -> Runtime:
    global _runtime
    writable = project
    try:
        with (project / ".write-probe").open("w"):
            pass
        (project / ".write-probe").unlink()
    except OSError:
        writable = user
        writable.mkdir(parents=True, exist_ok=True)
    path = project / "C7.ini"
    if not path.exists():
        path = writable / "C7.ini"
    settings = Settings(path)
    _runtime = Runtime(project, settings, MediaCatalog(project, settings), writable)
    return _runtime


def services() -> Runtime:
    if _runtime is None:
        raise RuntimeError("Game services have not been initialized")
    return _runtime
