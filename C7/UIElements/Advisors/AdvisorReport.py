from typing import Callable, cast
from py4godot.classes import gdclass
from py4godot.classes.CenterContainer import CenterContainer
from py4godot.classes.Control import Control
from py4godot.classes.ItemList import ItemList
from py4godot.classes.Label import Label
from py4godot.classes.Texture2D import Texture2D
from py4godot.classes.TextureRect import TextureRect
from py4godot.classes.BaseButton import BaseButton
from py4godot.classes.core import Vector2


EMPTY: dict[str, str] = {
    "Culture": "Found a city to begin accumulating culture.",
    "Trade": "No strategic or luxury resources discovered.",
    "Military": "No units in service.",
    "Foreign": "No contact with another civilization yet.",
}

TABS: list[str] = ["Treaties", "Trades", "Details"]


@gdclass
class AdvisorReport(CenterContainer):
    _connections: list[tuple[BaseButton, Callable[[], None]]]
    _panel: Control
    _report: ItemList
    _page: str
    _tab: str

    def _ready(self) -> None:
        self._connections = []
        self._page = str(self.get_meta("advisor"))
        self._panel = cast(Control, self.get_node("%ReportPanel"))
        self._report = cast(ItemList, self._panel.get_node("Report"))
        self._tab = "Treaties"
        title = "CULTURAL" if self._page == "Culture" else self._page.upper()
        cast(Label, self._panel.get_node("Title")).text = title + " ADVISOR"
        self._connect(cast(BaseButton, self._panel.get_node("Exit")), self.close)
        if self._page == "Military":
            self._report.set_position(Vector2.new3(195, 240))
            self._report.set_size(Vector2.new3(500, 425))
            cast(Control, self._panel.get_node("Support")).show()
        elif self._page == "Foreign":
            self._report.set_size(Vector2.new3(600, 480))
            for tab in TABS:
                self._connect(cast(BaseButton, self.get_node("%Tabs/" + tab + "Button")), self._tab_callback(tab))

    def ShowAdvisor(self) -> None:
        self.show()
        self._report.clear()
        portrait = self._panel.get_node("Data").call("Refresh", self._page, self._tab, self)
        cast(TextureRect, self._panel.get_node("Portrait")).texture = cast(Texture2D, portrait)
        if self._report.item_count == 0:
            message = "No active trade agreements." if self._page == "Foreign" and self._tab == "Trades" else EMPTY[self._page]
            self._report.add_item(message)

    def select_tab(self, selected: str) -> None:
        self._tab = selected
        for tab in TABS:
            cast(Control, self.get_node("%Tabs/" + tab)).visible = tab == selected
        self.ShowAdvisor()

    def add_city(self, name: str, culture: int, per_turn: int) -> None:
        self._report.add_item(f"{name}   ·   {culture} culture   ·   +{per_turn} per turn")

    def add_resource(self, name: str, luxury: bool, controlled: int, connected: int, icon: Texture2D) -> None:
        category = "Luxury" if luxury else "Strategic"
        self._report.add_item(f"{name}   ·   {category}   ·   {controlled} in borders   ·   {connected} at capital", icon)

    def add_unit(self, name: str, count: int, icon: Texture2D) -> None:
        self._report.add_item(f"{name}   × {count}", icon)

    def show_support(self, total: int, allowed: int, cost: int) -> None:
        support = self._panel.get_node("Support")
        cast(Label, support.get_node("Total")).text = f"Total Units\n{total}"
        cast(Label, support.get_node("Allowed")).text = f"Allowed Units\n{allowed}"
        cast(Label, support.get_node("Cost")).text = f"Unit Support Cost\n{cost} gold/turn"

    def add_leader(self, nation: str, leader: str) -> None:
        self._report.add_item(f"{nation}   ·   {leader}")

    def add_gold_deal(self, nation: str, direction: str, amount: int) -> None:
        self.add_deal(nation, direction, f"{amount} gold per turn")

    def add_deal(self, nation: str, direction: str, item: str) -> None:
        self._report.add_item(f"{nation}   ·   {direction}   ·   {item}")

    def close(self) -> None:
        self.hide()

    def _connect(self, button: BaseButton, callback: Callable[[], None]) -> None:
        button.pressed.connect(callback)
        self._connections.append((button, callback))

    def _tab_callback(self, tab: str) -> Callable[[], None]:
        def callback() -> None:
            self.select_tab(tab)
        return callback

    def _exit_tree(self) -> None:
        for button, callback in self._connections:
            button.pressed.disconnect(callback)
        self._connections.clear()
