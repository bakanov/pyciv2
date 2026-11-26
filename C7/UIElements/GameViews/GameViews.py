from typing import cast
from py4godot.classes import gdclass
from py4godot.classes.CenterContainer import CenterContainer
from py4godot.classes.Control import Control


@gdclass
class GameViews(CenterContainer):
    """Select the report requested by a keyboard shortcut or status menu."""

    def _ready(self) -> None:
        self.hide()

    def hide_reports(self) -> None:
        for index in range(self.get_child_count()):
            cast(Control, self.get_child(index)).hide()
        self.hide()

    def show_report(self, action: str) -> None:
        self.hide_reports()
        names = {
            "show_wonders_view": "WondersView",
            "show_victory_status_view": "VictoryStatusView",
            "show_palace_view": "PalaceView",
            "show_space_race_view": "SpaceRaceView",
            "show_demographics_view": "DemographicsView",
        }
        if action not in names:
            return
        report = cast(Control, self.get_node(names[action]))
        if action in ("show_victory_status_view", "show_palace_view"):
            report.call("ShowView")  # Recalculate rankings from the current turn.
        else:
            report.call("show_report")
        self.show()

    def advisor_opened(self, advisor: str) -> None:
        self.hide_reports()
