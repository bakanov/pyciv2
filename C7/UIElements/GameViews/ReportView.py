"""Render current game reports on their original backgrounds."""
from typing import cast

from py4godot.classes import gdclass
from py4godot.classes.Button import Button
from py4godot.classes.CenterContainer import CenterContainer
from py4godot.classes.Label import Label
from py4godot.classes.ScrollContainer import ScrollContainer

from openciv3.advisor_reports import demographics_report, world_report
from openciv3.runtime import services
from openciv3.victory import can_launch_spaceship


@gdclass
class ReportView(CenterContainer):
    def show_report(self) -> None:
        game = services().pending_game
        if game is None:
            return
        body = cast(Label, self.get_node('Background/Details/Columns/Body'))
        secondary = cast(Label, self.get_node('Background/Details/Columns/Secondary'))
        name = str(self.name)
        if name == 'DemographicsView':
            primary_rows, secondary_rows = demographics_report(game, game.human_player)
            secondary.text = '\n'.join(secondary_rows)
            secondary.show()
        else:
            primary_rows = world_report(game, game.human_player, name)
            secondary.hide()
        body.text = '\n'.join(primary_rows)
        if name == 'SpaceRaceView':
            launch = cast(Button, self.get_node('Background/Launch'))
            launch.disabled = services().observer_mode or not can_launch_spaceship(game, game.human_player)
        cast(ScrollContainer, self.get_node('Background/Details')).scroll_vertical = 0
        self.show()

    def request_spaceship_launch(self) -> None:
        error = self.get_tree().current_scene.call('launch_spaceship')
        if error:
            self.show_report()
        else:
            self.hide()

    def close_report(self) -> None:
        self.hide()
