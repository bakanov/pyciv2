from random import randint
from typing import Callable, cast
from py4godot.classes import gdclass
from py4godot.classes.ResourceLoader import ResourceLoader
from py4godot.classes.AcceptDialog import AcceptDialog
from py4godot.classes.BaseButton import BaseButton
from py4godot.classes.CenterContainer import CenterContainer
from py4godot.classes.Control import Control
from py4godot.classes.Label import Label
from py4godot.classes.LineEdit import LineEdit
from py4godot.classes.Node import Node
from py4godot.classes.PackedScene import PackedScene

LANDFORMS: list[str] = ["Pangaea", "Continents", "Archipelago"]
GROUPS: dict[str, list[str]] = {
    "land": ["Pangaea60", "Pangaea70", "Pangaea80", "Continents60", "Continents70", "Continents80",
             "Archipelago60", "Archipelago70", "Archipelago80"],
    "climate": ["Arid", "Normal", "Wet"],
    "temperature": ["Cool", "Temperate", "Warm"],
    "age": ["Billion3", "Billion4", "Billion5"],
}


@gdclass
class WorldSetup(CenterContainer):
    _connections: list[tuple[BaseButton, Callable[[], None]]]
    _background: Control
    _draft: Node
    _choice: PackedScene
    _selected: dict[str, str]
    _size_index: int
    _activity: str
    _activities: list[str]

    def _ready(self) -> None:
        self._connections = []
        self._background = cast(Control, self.get_node("Background"))
        self._draft = self.get_node("Draft")
        error = str(self._draft.call("OpenDraft"))
        if error:
            self.show_error(error)
            return
        self._selected = {}
        for group, names in GROUPS.items():
            for name in names:
                self.connect_preview(group, name)
        self.select_preview("land", str(self._draft.call("DefaultLand")))
        self.select_preview("climate", str(self._draft.call("DefaultClimate")))
        self.select_preview("temperature", str(self._draft.call("DefaultTemperature")))
        self.select_preview("age", str(self._draft.call("DefaultAge")))

        self._choice = cast(PackedScene, ResourceLoader.instance().load("res://UIElements/NewGame/scenario_choice.tscn"))
        self._size_index = int(self._draft.call("DefaultSize"))
        sizes = [str(self._draft.call("SizeName", i)) for i in range(int(self._draft.call("SizeCount")))]
        self.add_options("WorldSizeButtonsScroller/WorldSizeButtonsContainer", sizes, self._size_index, "select_size")
        self._activity = str(self._draft.call("DefaultActivity"))
        self._activities = [str(self._draft.call("ActivityName", i)) for i in range(int(self._draft.call("ActivityCount")))]
        self.add_options("BarbActivityScroller/BarbActivityButtonsContainer", self._activities,
                         self._activities.index(self._activity), "select_activity")

    def select_preview(self, group: str, name: str) -> None:
        self._selected[group] = name
        for option in GROUPS[group]:
            cast(Control, self._background.get_node(option + "Large")).visible = option == name
        cast(BaseButton, self._background.get_node(name)).set_pressed_no_signal(True)
        if group == "land":
            for form in LANDFORMS:
                label = cast(Label, self._background.get_node(form + "Label"))
                label.text = form + " (" + name[-2:] + "% water)" if name.startswith(form) else form

    def add_options(self, path: str, names: list[str], selected: int, method: str) -> None:
        container = self._background.get_node(path)

        for index, name in enumerate(names + ["Random"]):
            button = cast(BaseButton, self._choice.instantiate())
            button.set("Text", name)
            button.set("FontSize", 0)
            button.set("textPosition", 1)
            container.add_child(button)
            button.set_pressed_no_signal(index == selected)
            button.call('UpdateVisuals')
            self.connect_option(button, method, index)

    def select_size(self, index: int) -> None:
        count = int(self._draft.call("SizeCount"))
        if index == count:
            index = randint(0, count - 1) if count else -1
        self._size_index = index

    def select_activity(self, index: int) -> None:
        if index == len(self._activities):
            index = randint(0, len(self._activities) - 1)
        self._activity = self._activities[index]

    def confirm(self) -> None:
        field = cast(LineEdit, self._background.get_node("SeedInput"))
        try:
            seed = int(field.text)
        except ValueError:
            field.grab_focus()
            return
        if seed < -2147483648 or seed > 2147483647:
            field.grab_focus()
            return
        land = self._selected["land"]
        error = str(self._draft.call("Commit", seed, self._size_index, self._activity, land[:-2], int(land[-2:]),
                       self._selected["climate"], self._selected["temperature"], int(self._selected["age"][-1])))
        if error:
            self.show_error(error)
            return
        self.get_tree().change_scene_to_file("res://UIElements/NewGame/player_setup.tscn")

    def cancel(self) -> None:
        self.get_tree().change_scene_to_file("res://UIElements/MainMenu/main_menu.tscn")

    def connect_preview(self, group: str, name: str) -> None:
        button = cast(BaseButton, self._background.get_node(name))
        def callback() -> None:
            self.select_preview(group, name)
        self._connections.append((button, callback))
        button.pressed.connect(callback)

    def connect_option(self, button: BaseButton, method: str, index: int) -> None:
        def callback() -> None:
            for sibling in button.get_parent().get_children():
                cast(BaseButton, sibling).set_pressed_no_signal(sibling == button)
                sibling.call('UpdateVisuals')
            if method == 'select_size':
                self.select_size(index)
            else:
                self.select_activity(index)
        self._connections.append((button, callback))
        button.pressed.connect(callback)

    def show_error(self, message: str) -> None:
        cast(BaseButton, self._background.get_node('Confirm')).disabled = True
        dialog = cast(AcceptDialog, self.get_node('LoadError'))
        dialog.dialog_text = message
        dialog.popup_centered()

    def _exit_tree(self) -> None:
        for button, callback in self._connections:
            button.pressed.disconnect(callback)
        self._connections.clear()
