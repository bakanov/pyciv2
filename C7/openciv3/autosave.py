"""Turn-start snapshots with the legacy turn-zero retention policy."""
from dataclasses import dataclass
from pathlib import Path
import re

from .savegame import save
from .turn_controller import TurnController

_NAME = re.compile(r'Auto-Turn-([0-9]+)\.c7py\Z')


def candidates(folder: Path) -> list[tuple[int, Path]]:
    if not folder.exists():
        return []
    return [(int(match[1]), path) for path in folder.iterdir()
            if (match := _NAME.fullmatch(path.name)) is not None
            and path.is_file() and not path.is_symlink()]


def select_to_prune(files: list[tuple[int, Path]], keep: int, current: Path | None) -> list[Path]:
    later = sorted(((turn, path) for turn, path in files if turn != 0 and path != current),
                   key=lambda item: (item[0], item[1].name), reverse=True)
    # A resumed older turn must not immediately prune the snapshot just written.
    current_is_later = any(turn != 0 and path == current for turn, path in files)
    retained = max(0, keep - int(current_is_later))
    return [path for _, path in later[retained:]]


@dataclass
class Autosaves:
    folder: Path
    fresh_game: bool = False
    _last_turn: int = -1

    def perform(self, controller: TurnController, keep: int) -> Path | None:
        game = controller.game
        turn = controller.human_turn
        if turn is None or turn.turn != game.turn or game.players[turn.owner].has_played_current_turn:
            raise ValueError('Autosave requires the current human turn')
        if self._last_turn == game.turn:
            return None
        keep = max(0, min(99, keep))
        path = self.folder / f'Auto-Turn-{game.turn:03d}.c7py' if game.turn == 0 or keep else None
        if path is not None:
            save(controller, path)
        files = candidates(self.folder)
        if self.fresh_game and path is not None:
            obsolete = [other for _, other in files if other != path]
            self.fresh_game = False
        else:
            obsolete = select_to_prune(files, keep, path)
        self._last_turn = game.turn
        for old in obsolete:
            old.unlink()
        return path
