from typing import cast
from py4godot.classes import gdclass
from py4godot.classes.CenterContainer import CenterContainer
from py4godot.classes.Control import Control


ADVISORS = {
    "show_domestic_advisor": "DomesticAdvisor",
    "show_trade_advisor": "TradeAdvisor",
    "show_military_advisor": "MilitaryAdvisor",
    "show_foreign_advisor": "ForeignAdvisor",
    "show_cultural_advisor": "CulturalAdvisor",
    "show_science_advisor": "ScienceAdvisor",
}


@gdclass
class Advisors(CenterContainer):
    def _ready(self) -> None:
        self.hide()

    def hide_pages(self) -> None:
        for name in ADVISORS.values():
            cast(Control, self.get_node(name)).hide()

    def dismiss(self) -> None:
        self.hide_pages()
        self.hide()

    def report_opened(self, action: str) -> None:
        self.dismiss()

    def show_advisor(self, action: str) -> None:
        if action not in ADVISORS:
            return
        self.hide_pages()
        self.get_node(ADVISORS[action]).call("ShowAdvisor")
        self.show()

    def request_close(self) -> None:
        science = cast(Control, self.get_node("ScienceAdvisor"))
        if science.visible:
            science.call("RequestClose")
        else:
            self.dismiss()
