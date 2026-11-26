from typing import cast

from py4godot.classes import gdclass
from py4godot.classes.core import Callable, Vector2, Vector2i
from py4godot.classes.ResourceLoader import ResourceLoader
from py4godot.classes.CenterContainer import CenterContainer
from py4godot.classes.GridContainer import GridContainer
from py4godot.classes.OptionButton import OptionButton
from py4godot.classes.PackedScene import PackedScene


@gdclass
class OpponentSelectors(GridContainer):
    _names: list[str]
    _slots: list[OptionButton]
    _choice: PackedScene
    _player: str
    _rows: int

    def _ready(self) -> None:
        self._names = ["NONE", "Random"]
        self._slots = []
        self._player = ""
        self._choice = cast(PackedScene, ResourceLoader.instance().load("res://UIElements/NewGame/opponent_choice.tscn"))

    def configure(self, count: int, player: str) -> None:
        self._player = player
        self.columns = 2 if count > 7 else 1
        self._rows = (count + self.columns - 1) // self.columns

    def add_nation(self, name: str) -> None:
        self._names.append(name)

    def add_slot(self, initial: str) -> None:
        box = CenterContainer.new()
        self.add_child(box)
        box.custom_minimum_size = Vector2.new3(312.0 / self.columns, 312.0 / self._rows)
        button = cast(OptionButton, self._choice.instantiate())
        box.add_child(button)
        button.custom_minimum_size = Vector2.new3(290.0 / self.columns, 0)
        popup = button.get_popup()
        popup.max_size = Vector2i.new3(popup.max_size.x, 300)
        popup.transparent_bg = False
        popup.add_theme_stylebox_override("panel", button.get_theme_stylebox("normal"))
        for index, name in enumerate(self._names):
            button.add_item(name)
            popup.set_item_as_radio_checkable(index, False)
            popup.set_item_as_checkable(index, False)
        button.select(self._names.index(initial) if initial in self._names else 1)
        self._slots.append(button)
        button.connect("item_selected", Callable.new2(self, "refresh"))

    def player_changed(self, name: str) -> None:
        self._player = name
        self.refresh(0)

    def refresh(self, index: int) -> None:
        taken = {self._player}
        for button in self._slots:
            choice = button.selected
            if choice > 1:
                if self._names[choice] in taken:
                    button.select(1)
                else:
                    taken.add(self._names[choice])
        for button in self._slots:
            for i, name in enumerate(self._names):
                button.set_item_disabled(i, i > 1 and i != button.selected and name in taken)

    def set_all(self, selection: int) -> None:
        for button in self._slots:
            button.select(selection)
        self.refresh(0)

    def selection(self, slot: int) -> str:
        return self._names[int(self._slots[slot].selected)]
