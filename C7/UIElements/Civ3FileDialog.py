from py4godot.classes import gdclass
from py4godot.classes.FileDialog import FileDialog, FileMode, Access
from py4godot.classes.Node import Node


@gdclass
class Civ3FileDialog(FileDialog):
    _scenario: bool
    _services: Node

    def _ready(self) -> None:
        self._services = self.get_node("/root/GlobalSingleton")
        self._scenario = False
        self.file_mode = FileMode.FILE_MODE_OPEN_FILE
        self.access = Access.ACCESS_FILESYSTEM

    def open_scenarios(self, directory: str) -> None:
        self._scenario = True
        self.clear_filters()
        self.add_filter('*.biq, *.BIQ', 'Civilization III Conquests scenarios')
        self.current_dir = directory

    def prefill_latest(self) -> None:
        self._scenario = False
        self.file_mode = FileMode.FILE_MODE_OPEN_FILE
        self.clear_filters()
        self.add_filter('*.c7py', 'OpenCiv3 games')
        self.add_filter('*.json, *.zip', 'Legacy OpenCiv3 games')
        if bool(self._services.call('ClassicMediaAvailable')):
            self.add_filter('*.sav, *.SAV', 'Civilization III Conquests saves')
        self.current_dir = str(self._services.call("LatestSaveDirectory"))
        name = str(self._services.call("LatestSaveName"))
        if name:
            self.current_file = name

    def prepare_save(self, directory: str, name: str) -> None:
        self.file_mode = FileMode.FILE_MODE_SAVE_FILE
        self.current_dir = directory
        if name:
            self.current_file = name

    def on_file_selected(self, path: str) -> None:
        if self.file_mode == FileMode.FILE_MODE_SAVE_FILE:
            self.get_tree().current_scene.call('save_game', path)
            return
        if self._scenario:
            if not self._services.call("ClassicMediaAvailable"):
                self.hide()
                self.get_parent().call('show_load_error', 'Select Civilization III media before loading a scenario.')
                return
            self._services.call("SetLoadPath", path)
            scene = 'res://UIElements/NewGame/scenario_setup.tscn'
        else:
            error = str(self._services.call('LoadSavedGame', path))
            if error:
                self.hide()
                self.get_parent().call('show_load_error', error)
                return
            scene = 'res://PythonGame.tscn'
        self.get_tree().change_scene_to_file(scene)
