"""Victory report view backed exclusively by the typed game state."""
from typing import cast
from py4godot.classes import gdclass
from py4godot.classes.CenterContainer import CenterContainer
from py4godot.classes.GridContainer import GridContainer
from py4godot.classes.Label import Label
from py4godot.classes.ScrollContainer import ScrollContainer
from py4godot.classes.TextServer import AutowrapMode
from py4godot.classes.core import Vector2, Color
from openciv3.runtime import services
from openciv3.victory_report import victory_report


@gdclass
class VictoryStatusView(CenterContainer):
    def ShowView(self) -> None:
        game = services().pending_game
        if game is None:
            return
        self.show_for(game.human_player)

    def show_for(self, owner: int) -> None:
        game = services().pending_game
        if game is None:
            return
        report = victory_report(game, owner)
        header = cast(GridContainer, self.get_node('VictoryStatusBG/GridHeader'))
        scroll = cast(ScrollContainer, self.get_node('VictoryStatusBG/Standings'))
        grid = cast(GridContainer, scroll.get_node('Grid'))
        for container in (header, grid):
            while container.get_child_count():
                child = container.get_child(0)
                container.remove_child(child)
                child.queue_free()
        for text in ('To Win', report.civilization, 'Top Rival'):
            self._label(header, text, 245, 18)
        for section in report.sections:
            self._label(grid, section.title, 185, 20)
            for column in range(1, 6):
                self._label(grid, '', 52 if column % 2 else 174, 14)
            for row in section.rows:
                for column, text in enumerate(row):
                    self._label(grid, text, 52 if column % 2 else 174, 14)
        scroll.scroll_vertical = 0
        self.get_viewport().gui_release_focus()
        self.show()

    def _label(self, parent: GridContainer, text: str, width: int, size: int) -> None:
        label = Label.new()
        label.text = text
        label.add_theme_color_override('font_color', Color.new4(0, 0, 0, 1))
        label.custom_minimum_size = Vector2.new3(width, 0)
        label.autowrap_mode = AutowrapMode.AUTOWRAP_WORD_SMART
        label.add_theme_font_size_override('font_size', size)
        parent.add_child(label)

    def close_report(self) -> None:
        self.hide()
