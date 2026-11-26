from typing import cast

from py4godot.classes import gdclass
from py4godot.classes.ProjectSettings import ProjectSettings
from py4godot.classes.BaseButton import BaseButton
from py4godot.classes.Control import Control
from py4godot.classes.FileDialog import FileDialog
from py4godot.classes.Node import Node
from py4godot.classes.AcceptDialog import AcceptDialog


@gdclass
class MainMenu(Node):
    _services: Node
    _audio: Node
    _buttons: Control
    _media_options: Control
    _saves: FileDialog
    _scenarios: FileDialog

    def _ready(self) -> None:
        self.get_window().title = str(ProjectSettings.instance().get_setting("application/config/name"))
        self._services = self.get_node("/root/GlobalSingleton")
        self._audio = self.get_node("/root/GlobalAudioManager")
        self._buttons = cast(Control, self.get_node("%MainMenuContainer"))
        self._media_options = cast(Control, self.get_node("%NoCiv3Options"))
        self._saves = cast(FileDialog, self.get_node("LoadDialog"))
        self._scenarios = cast(FileDialog, self.get_node("LoadScenarioDialog"))
        self.refresh_menu()
        self._audio.call("play_music", "menu.main_menu_1")

    def refresh_menu(self) -> None:
        self._services.call("ResetLoadGameFields")
        self._scenarios.call("open_scenarios", self._services.call("ScenarioDirectory"))
        classic = bool(self._services.call("ClassicMediaAvailable"))
        standalone = bool(self._services.call("UsesStandaloneMedia"))
        standalone_available = bool(self._services.call("StandaloneMediaAvailable"))
        self._buttons.visible = standalone_available if standalone else classic
        self._media_options.visible = not self._buttons.visible
        cast(BaseButton, self._media_options.get_node("UseStandaloneMode")).visible = standalone_available
        toggle = cast(BaseButton, self._buttons.get_node("ToggleGraphics"))
        toggle.visible = classic and standalone_available
        toggle.call("set_label", "Use Civilization III Media" if standalone else "Use OpenCiv3 Media")

    def click(self) -> None:
        self._audio.call("play_sound", "UI", "buttons.button_1")

    def new_game(self) -> None:
        self.click()
        self.get_tree().change_scene_to_file("res://UIElements/NewGame/world_setup.tscn")

    def quick_start(self) -> None:
        self.click()
        self.get_tree().change_scene_to_file("res://UIElements/NewGame/quick_start.tscn")

    def open_saves(self) -> None:
        self.click()
        self._saves.call("prefill_latest")
        self._saves.popup()

    def open_scenarios(self) -> None:
        self.click()
        self._scenarios.popup()

    def show_load_error(self, message: str) -> None:
        dialog = cast(AcceptDialog, self.get_node('LoadError'))
        dialog.dialog_text = message
        dialog.popup_centered()

    def preferences(self) -> None:
        self.click()
        cast(Control, self.get_node("Preferences")).show()

    def credits(self) -> None:
        self.get_tree().change_scene_to_file("res://UIElements/Credits/Credits.tscn")

    def quit_game(self) -> None:
        self.get_tree().quit()

    def toggle_media(self) -> None:
        self._services.call("ToggleStandaloneMode")
        self.get_tree().reload_current_scene()

    def locate_media(self) -> None:
        cast(FileDialog, self.get_node("SetCiv3HomeDialog")).popup()

    def select_directory(self, path: str) -> None:
        if self._services.call("SetClassicMediaDirectory", path):
            self.get_tree().reload_current_scene()
        else:
            self.show_load_error("The selected directory does not contain Civilization III media.")

    def use_standalone(self) -> None:
        self._services.call("ActivateStandaloneMedia")
        self.get_tree().reload_current_scene()
