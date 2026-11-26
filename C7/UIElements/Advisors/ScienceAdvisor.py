"""Science advisor with scenario tree coordinates and a scrollable grid."""
from typing import Callable, cast
from py4godot.classes import gdclass
from py4godot.classes.CenterContainer import CenterContainer
from py4godot.classes.TextureRect import TextureRect
from py4godot.classes.Button import Button
from py4godot.classes.BaseButton import BaseButton
from py4godot.classes.Control import Control
from py4godot.classes.Label import Label
from py4godot.classes.ScrollContainer import ScrollContainer
from py4godot.classes.GridContainer import GridContainer
from py4godot.classes.Input import Input
from py4godot.classes.AcceptDialog import AcceptDialog
from py4godot.classes.InputEvent import InputEvent
from py4godot.classes.InputEventMouseButton import InputEventMouseButton
from py4godot.classes.RichTextLabel import RichTextLabel
from py4godot.classes.core import Vector2
from openciv3.runtime import services
from openciv3.pedia import PediaIcons
from openciv3.codex import Codex, CodexEntry
from openciv3.science_report import science_report, crowded_tree
from openciv3.godot_media import load_texture, load_descriptor
from UIElements.Advisors.TechBox import create_card, ERA_KEYS


@gdclass
class ScienceAdvisor(CenterContainer):
    _era: int = -1
    _use_grid: bool | None = None
    _connections: list[tuple[BaseButton, Callable[[], None]]]
    _cards: list[tuple[BaseButton, Callable[[], None], Callable[[InputEvent], None] | None]]
    _pedia: PediaIcons
    _codex: Codex

    def _ready(self) -> None:
        runtime = services()
        encoding = runtime.text_encoding
        self._connections = []
        self._cards = []
        self._pedia = PediaIcons.load_layers(runtime.media.resolve_all('Text/PediaIcons.txt', required=False), encoding)
        self._codex = Codex.load_layers(runtime.media.resolve_all('Text/Civilopedia.txt', required=False), encoding)
        for name, callback in (('Close', self.RequestClose), ('Previous', self.previous_era),
                               ('Next', self.next_era), ('Layout', self.toggle_layout)):
            button = cast(BaseButton, self.get_node('Background/' + name))
            button.pressed.connect(callback)
            self._connections.append((button, callback))

    def _clear_cards(self) -> None:
        for button, callback, article_callback in self._cards:
            button.pressed.disconnect(callback)
            if article_callback is not None:
                button.gui_input.disconnect(article_callback)
            button.get_parent().remove_child(button)
            button.queue_free()
        self._cards.clear()

    def ShowAdvisor(self) -> None:
        game = services().pending_game
        if game is None:
            return
        player = game.players[game.human_player]
        if self._era < 0:
            self._era = player.era
        self._era = max(0, min(3, self._era))
        background = cast(TextureRect, self.get_node('Background'))
        background.texture = load_texture('advisors.science.background.' + ERA_KEYS[self._era])
        cast(TextureRect, self.get_node('Background/Portrait')).texture = load_descriptor(
            services().media.atlas_texture('advisor_heads', era=player.era, kind='Happy', path_key='science_path'), services().media)
        cast(Control, self.get_node('Background/Previous')).visible = self._era > 0
        cast(Control, self.get_node('Background/Next')).visible = self._era < 3
        self._clear_cards()
        cards = science_report(game, game.human_player, self._era)
        rectangles: list[tuple[float, float, float, float]] = []
        boxes: list[BaseButton] = []
        for card in cards:
            entry = self._codex.entries.get(card.civilopedia)
            button = create_card(card, self._pedia, entry.summary if entry is not None else '')
            background.add_child(button)
            button.set_position(Vector2.new3(card.x, card.y))
            rectangles.append((card.x, card.y, button.size.x, button.size.y))
            callback = self._choose_callback(card.index)
            button.pressed.connect(callback)
            article_callback = None
            if entry is not None and entry.article:
                article_callback = self._article_callback(button, card.caption, entry)
                button.gui_input.connect(article_callback)
            self._cards.append((button, callback, article_callback))
            boxes.append(button)
        grid = crowded_tree(tuple(rectangles)) if self._use_grid is None else self._use_grid
        scroll = cast(ScrollContainer, self.get_node('Background/Scroll'))
        scroll.visible = grid
        if grid:
            container = cast(GridContainer, self.get_node('Background/Scroll/Grid'))
            for index in sorted(range(len(cards)), key=lambda i: (cards[i].x, cards[i].y)):
                button = boxes[index]
                background.remove_child(button)
                container.add_child(button)
            scroll.scroll_vertical = 0
        cast(Button, self.get_node('Background/Layout')).text = 'Show tech tree' if grid else 'Show tech grid'
        cast(Label, self.get_node('Background/Advice')).text = 'Choose research; Shift-click to queue. Right-click a card for its Civilopedia entry.'
        self.show()

    def _choose_callback(self, technology: int) -> Callable[[], None]:
        def callback() -> None:
            error = self.get_tree().current_scene.call('advisor_research', technology, Input.instance().is_key_pressed(4194325))
            self.ShowAdvisor()
            if error:
                cast(Label, self.get_node('Background/Advice')).text = str(error)
        return callback

    def _article_callback(self, button: BaseButton, caption: str, entry: CodexEntry) -> Callable[[InputEvent], None]:
        def callback(event: InputEvent) -> None:
            if isinstance(event, InputEventMouseButton) and event.button_index == 2 and event.pressed:
                button.accept_event()
                dialog = cast(AcceptDialog, self.get_node('Civilopedia'))
                dialog.title = entry.display_name or caption
                cast(RichTextLabel, dialog.get_node('Article')).text = entry.article
                dialog.popup_centered()
        return callback

    def RequestClose(self) -> None:
        game = services().pending_game
        if game is not None:
            player = game.players[game.human_player]
            if player.researching is None and any(index not in player.known_technologies and tech.era <= player.era
                                                 for index, tech in enumerate(game.scenario.rules.technologies)):
                cast(Label, self.get_node('Background/Advice')).text = 'Choose a technology to research first.'
                return
        self.hide()

    def previous_era(self) -> None:
        self._era = max(0, self._era - 1)
        self.ShowAdvisor()

    def next_era(self) -> None:
        self._era = min(3, self._era + 1)
        self.ShowAdvisor()

    def toggle_layout(self) -> None:
        self._use_grid = not cast(Control, self.get_node('Background/Scroll')).visible
        self.ShowAdvisor()

    def _exit_tree(self) -> None:
        self._clear_cards()
        for button, callback in self._connections:
            button.pressed.disconnect(callback)
        self._connections.clear()
