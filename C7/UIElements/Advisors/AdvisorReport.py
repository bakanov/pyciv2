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

from openciv3.advisor_reports import culture_report, foreign_deals_report, foreign_report, military_report, resource_report
from openciv3.game_state import GameState
from openciv3.godot_media import load_descriptor, unit_media
from openciv3.media import MediaCatalog
from openciv3.runtime import services
from openciv3.unit_media import unit_icon_index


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
        runtime = services()
        game = runtime.pending_game
        if game is None:
            raise ValueError('An advisor requires a game')
        self.show()
        self._report.clear()
        self._populate_report(game, runtime.media)
        portrait = runtime.media.atlas_texture('advisor_heads', era=game.players[game.human_player].era,
                                               kind='Happy', path_key=self._page.lower() + '_path')
        cast(TextureRect, self._panel.get_node("Portrait")).texture = load_descriptor(portrait, runtime.media)
        if self._report.item_count == 0:
            message = "No active trade agreements." if self._page == "Foreign" and self._tab == "Trades" else EMPTY[self._page]
            self._report.add_item(message)

    def _populate_report(self, game: GameState, media: MediaCatalog) -> None:
        owner = game.human_player
        rules = game.scenario.rules
        if self._page == 'Culture':
            for row in culture_report(game, owner):
                self.add_city(row.name, row.culture, row.per_turn)
        elif self._page == 'Military':
            report = military_report(game, owner)
            era = game.scenario.era_identifier(game.players[owner].era)
            pedia = unit_media().pedia if era and media.resolve_all('Text/PediaIcons.txt', required=False) else None
            for unit in report.units:
                icon_index = unit_icon_index(rules.units[unit.prototype], pedia, era=era)
                icon = load_descriptor(media.atlas_texture('unit_icons', icon_index), media)
                self.add_unit(unit.name, unit.count, icon)
            self.show_support(report.support.total, report.support.allowed, report.support.cost)
        elif self._page == 'Trade':
            for resource in resource_report(game, owner):
                icon = load_descriptor(media.atlas_texture('resources.large', rules.resources[resource.resource].icon), media)
                self.add_resource(resource.name, resource.luxury, resource.controlled, resource.connected, icon)
        elif self._page == 'Foreign':
            if self._tab == 'Trades':
                for deal in foreign_deals_report(game, owner):
                    item = f'{deal.item} · {deal.status}' if deal.status else deal.item
                    self.add_deal(deal.nation, deal.direction, item)
            else:
                for other in foreign_report(game, owner):
                    if self._tab == 'Treaties':
                        terms = ['At war' if other.at_war else 'At peace']
                        if other.right_of_passage:
                            terms.append('Right of passage')
                        if other.mutual_protection:
                            terms.append('Mutual protection pact')
                        self.add_leader(other.name, ' · '.join(terms))
                    else:
                        self.add_leader(other.name, other.leader)
        else:
            raise ValueError('Unknown advisor: ' + self._page)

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

    def add_deal(self, nation: str, direction: str, item: str) -> None:
        self._report.add_item(f"{nation}   ·   {direction}   ·   {item}")

    def close(self) -> None:
        self.get_tree().current_scene.call('close_active_report')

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
