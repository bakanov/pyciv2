from random import Random
from tempfile import TemporaryDirectory
from pathlib import Path

from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from openciv3.runtime import services
from openciv3.savegame import load, save
from openciv3.turn_controller import HumanTurn, TurnController
from openciv3.settings import Settings


@gdclass
class SaveGameSmoke(Node):
    _temporary: TemporaryDirectory[str]
    _original_settings: Settings
    _saved: TurnController

    def block_autosave_folder(self) -> None:
        folder = services().settings.save_folder
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'Auto').write_text('Deliberate test obstruction')

    def check_autosave(self, turn: int) -> bool:
        runtime = services()
        path = runtime.settings.save_folder / 'Auto' / f'Auto-Turn-{turn:03d}.c7py'
        restored = load(path)
        assert restored.game == runtime.pending_game
        assert restored.game.turn == turn
        assert (path.parent / 'Auto-Turn-000.c7py').exists()
        assert Path(runtime.settings.get('LastGame', 'LastWorldSave')) == path.parent / 'Auto-Turn-000.c7py'
        restored.game.validate()
        return True

    def prepare_ui(self) -> str:
        runtime = services()
        self._original_settings = runtime.settings
        self._temporary = TemporaryDirectory(prefix='openciv3-save-ui-')
        settings_path = Path(self._temporary.name) / 'C7.ini'
        settings_path.write_bytes(runtime.settings.path.read_bytes())
        settings = Settings(settings_path)
        if runtime.settings.civ3_root is not None:
            settings.set('locations', 'civ3InstallDir', str(runtime.settings.civ3_root))
        settings.set('locations', 'SaveFolder', self._temporary.name)
        runtime.settings = settings
        game = runtime.pending_game
        assert game is not None
        game.players[game.human_player].gold = 4321
        game.next_unit_id += 100
        unit = next(unit for unit in game.units if unit.owner == game.human_player)
        unit.movement_remaining = 0
        unit.goto_destination = (unit.x, unit.y)
        return str(Path(self._temporary.name) / 'game.c7py')

    def capture_saved(self, path: str) -> bool:
        self._saved = load(Path(path))
        return self._saved.game == services().pending_game

    def invalid_save(self) -> str:
        path = Path(self._temporary.name) / 'broken.c7py'
        path.write_bytes(b'not a gzip save')
        return str(path)

    def check_resaved(self, path: str) -> bool:
        restored = load(Path(path))
        assert restored.game == self._saved.game
        assert restored.rng.getstate() == self._saved.rng.getstate()
        assert restored.ai.plans == self._saved.ai.plans
        return True

    def cleanup_ui(self) -> None:
        runtime = services()
        runtime.settings = self._original_settings
        self._temporary.cleanup()

    def run(self) -> bool:
        game = services().pending_game
        assert game is not None
        controller = TurnController(game, Random(game.seed))
        assert isinstance(controller.advance(), HumanTurn)
        path = services().project.parent / '.tools' / 'python-save-smoke.c7py'
        save(controller, path)
        restored = load(path)
        assert restored.game == game
        assert restored.rng.getstate() == controller.rng.getstate()
        assert restored.advance() == controller.human_turn
        assert restored.game.world is restored.game.scenario.world
        restored.game.validate()
        path.unlink()
        return True
