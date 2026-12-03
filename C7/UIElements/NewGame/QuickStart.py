from concurrent.futures import Future
from secrets import randbelow
from threading import Thread
from typing import cast

from py4godot.classes import gdclass
from py4godot.classes.AcceptDialog import AcceptDialog
from py4godot.classes.Control import Control
from openciv3.game_state import GameState
from Textures.godot_media import set_scenario_media
from openciv3.quick_start import quick_start_game
from openciv3.runtime import services
from openciv3.settings import Settings


def _generate(result: Future[GameState], settings: Settings, seed: int) -> None:
    if not result.set_running_or_notify_cancel():
        return
    try:
        result.set_result(quick_start_game(settings, seed))
    except Exception as error:
        result.set_exception(error)


@gdclass
class QuickStart(Control):
    _result: Future[GameState]
    _finished: bool = False

    def _ready(self) -> None:
        runtime = services()
        runtime.pending_game = None
        runtime.pending_controller = None
        runtime.dawn_game = None
        runtime.load_path = ''
        self._finished = False
        self._result = Future()
        # Generation is pure Python. Only the main thread publishes services,
        # creates textures, touches Godot nodes or changes scenes.
        Thread(target=_generate, args=(self._result, runtime.settings, randbelow(2147483647)),
               daemon=True, name='OpenCiv3 world generation').start()

    def _process(self, delta: float) -> None:
        if self._finished or not self._result.done():
            return
        self._finished = True
        try:
            game = self._result.result()
        except Exception as error:
            self.show_error(str(error))
            return
        runtime = services()
        runtime.stage_generated_game(game)
        set_scenario_media(game.scenario.options.mod_paths)
        self.get_tree().call_deferred('change_scene_to_file', 'res://PythonGame.tscn')

    def show_error(self, message: str) -> None:
        dialog = cast(AcceptDialog, self.get_node('Error'))
        dialog.dialog_text = message
        dialog.popup_centered()

    def back(self) -> None:
        self.get_tree().change_scene_to_file('res://UIElements/MainMenu/main_menu.tscn')
