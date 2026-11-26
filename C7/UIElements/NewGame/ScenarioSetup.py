from typing import Callable, cast

from py4godot.classes import gdclass
from py4godot.classes.core import Vector2
from py4godot.classes.ResourceLoader import ResourceLoader
from py4godot.classes.AcceptDialog import AcceptDialog
from py4godot.classes.BaseButton import BaseButton
from py4godot.classes.CenterContainer import CenterContainer
from py4godot.classes.GridContainer import GridContainer
from py4godot.classes.Label import Label
from py4godot.classes.Node import Node
from py4godot.classes.PackedScene import PackedScene
from py4godot.classes.Texture2D import Texture2D
from py4godot.classes.TextureRect import TextureRect


@gdclass
class ScenarioSetup(CenterContainer):
    _draft: Node
    _civilization: str
    _difficulty: str
    _descriptions: dict[str, str]
    _custom_game: bool
    _opponents: GridContainer
    _choices: PackedScene
    _civilization_buttons: dict[str, BaseButton]
    _difficulty_buttons: dict[str, BaseButton]
    _connections: list[tuple[BaseButton, Callable[[], None]]]

    def _ready(self) -> None:
        self._connections = []
        self._draft = self.get_node("Draft")
        error = str(self._draft.call("OpenDraft"))
        if error:
            self.show_error(error)
            return
        self._custom_game = self.has_node("Background/OpponentListScroller")
        count = int(self._draft.call("PlayableCount"))
        levels_count = int(self._draft.call("DifficultyCount"))
        if not count or not levels_count:
            self.show_error("The scenario needs a playable civilization and a difficulty level.")
            return

        self._choices = cast(PackedScene, ResourceLoader.instance().load("res://UIElements/NewGame/scenario_choice.tscn"))
        self._descriptions = {}
        self._civilization_buttons = {}
        self._difficulty_buttons = {}
        players = cast(GridContainer, self.get_node("Background/CenterContainer/PlayerListContainer"))
        players.columns = max(1, (int(self._draft.call("CivilizationCount")) + 11) // 12)
        nations = [str(self._draft.call("CivilizationName", i)) for i in range(count)]
        first = nations[0]
        if self._custom_game:
            self._opponents = cast(GridContainer, self.get_node("Background/OpponentListScroller/OpponentListContainer"))
            preferred = str(self._draft.call("PreferredCivilization"))
            if "Netherlands" in nations:
                first = "Netherlands"
            if preferred in nations:
                first = preferred
            self.configure_opponents(nations, first)
            for rule in ["Domination", "Conquest"]:
                button = cast(BaseButton, self.get_node("Background/RulesContainer/" + rule))
                button.button_pressed = bool(self._draft.call(rule))
        for index, name in enumerate(nations):
            leader = str(self._draft.call("LeaderName", index))
            noun = str(self._draft.call("CivilizationNoun", index))
            traits = str(self._draft.call("Traits", index))
            self._descriptions[name] = f"{leader} of the {noun}\n({traits})"
            self._civilization_buttons[name] = self.add_choice(players, name, "select_civilization", name == first, 0)
        self.select_civilization(first)

        levels = cast(GridContainer, self.get_node("Background/DifficultyContainer"))
        names = [str(self._draft.call("DifficultyName", i)) for i in range(levels_count)]
        levels.columns = len(names)
        self._difficulty = "Regent" if "Regent" in names else names[0]
        if self._custom_game:
            preferred = str(self._draft.call("PreferredDifficulty"))
            if preferred in names:
                self._difficulty = preferred
        for name in names:
            box = CenterContainer.new()
            box.custom_minimum_size = Vector2.new3(843.0 / len(names), 0)
            levels.add_child(box)
            self._difficulty_buttons[name] = self.add_choice(box, name, "select_difficulty", name == self._difficulty, 2)

    def configure_opponents(self, nations: list[str], player: str) -> None:
        count = int(self._draft.call("OpponentCount"))
        self._opponents.call("configure", count, player)
        for name in nations:
            self._opponents.call("add_nation", name)
        for index in range(count):
            self._opponents.call("add_slot", str(self._draft.call("OpponentName", index)))

    def add_choice(self, parent: Node, name: str, method: str,
                   selected: bool, text_position: int) -> BaseButton:
        button = cast(BaseButton, self._choices.instantiate())
        button.set("Text", name)
        button.set("textPosition", text_position)
        if self._custom_game and text_position == 2:
            button.set("FontSize", 0)
        button.set_pressed_no_signal(selected)
        parent.add_child(button)
        handler = self.select_civilization if method == "select_civilization" else self.select_difficulty
        def callback() -> None:
            handler(name)
        self._connections.append((button, callback))
        button.pressed.connect(callback)
        return button

    def _exit_tree(self) -> None:
        for button, callback in self._connections:
            button.pressed.disconnect(callback)
        self._connections.clear()

    def mark_selected(self, buttons: dict[str, BaseButton], selected: str) -> None:
        # Keep radio selection in Python; native ButtonGroup wrappers can outlive
        # their resource when scene buttons are freed by py4godot.
        for name, button in buttons.items():
            button.set_pressed_no_signal(name == selected)
            button.call("UpdateVisuals")

    def select_civilization(self, name: str) -> None:
        self._civilization = name
        self.mark_selected(self._civilization_buttons, name)
        if self._custom_game:
            self._opponents.call("player_changed", name)
        portrait = cast(TextureRect, self.get_node("Background/LeaderPortrait"))
        portrait.texture = cast(Texture2D, self._draft.call("LeaderPortrait", name))
        cast(Label, self.get_node("Background/CivLabel")).text = self._descriptions[name]

    def select_difficulty(self, name: str) -> None:
        self._difficulty = name
        self.mark_selected(self._difficulty_buttons, name)

    def show_error(self, message: str) -> None:
        cast(BaseButton, self.get_node("Background/Confirm")).disabled = True
        cast(BaseButton, self.get_node("Background/Cancel")).disabled = False
        cast(Label, self.get_node("Background/LoadingLabel")).hide()
        dialog = cast(AcceptDialog, self.get_node("LoadError"))
        dialog.dialog_text = message
        dialog.popup_centered()

    def start_game(self) -> None:
        confirm = cast(BaseButton, self.get_node("Background/Confirm"))
        if confirm.disabled:
            return
        confirm.disabled = True
        cast(Label, self.get_node("Background/LoadingLabel")).show()
        cast(BaseButton, self.get_node("Background/Cancel")).disabled = True
        if self._custom_game:
            for index in range(int(self._draft.call("OpponentCount"))):
                self._draft.call("SetOpponent", index, str(self._opponents.call("selection", index)))
            rules = self.get_node("Background/RulesContainer")
            domination = cast(BaseButton, rules.get_node("Domination")).button_pressed
            conquest = cast(BaseButton, rules.get_node("Conquest")).button_pressed
            self._draft.call("Generate", self._civilization, self._difficulty, domination, conquest, True)
            return
        error = str(self._draft.call("GenerateScenario", self._civilization, self._difficulty))
        if error:
            self.show_error(error)

    def enter_game(self) -> None:
        self.get_tree().call_deferred("change_scene_to_file", "res://PythonGame.tscn")

    def back(self) -> None:
        self.get_tree().change_scene_to_file("res://UIElements/MainMenu/main_menu.tscn")
