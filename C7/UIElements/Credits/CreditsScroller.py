from typing import cast

from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from py4godot.classes.ScrollContainer import ScrollContainer
from py4godot.classes.VBoxContainer import VBoxContainer


@gdclass
class CreditsScroller(Node):
    _panel: ScrollContainer
    _content: VBoxContainer
    _pause: float
    _remainder: float
    _last_position: int

    def _ready(self) -> None:
        self._panel = cast(ScrollContainer, self.get_parent())
        self._content = cast(VBoxContainer, self._panel.get_child(0))
        self._pause = 0.0
        self._remainder = 0.0
        self._last_position = 0

    def _process(self, delta: float) -> None:
        position = self._panel.scroll_vertical
        if position < self._last_position:
            self._pause = 3.0
        self._last_position = position
        if self._pause > 0:
            self._pause -= delta
            return

        limit = int(self._content.size.y - self._panel.size.y)
        if position >= limit:
            return

        self._remainder += 24.0 * delta
        pixels = int(self._remainder)
        if pixels:
            self._remainder -= pixels
            self._last_position = min(position + pixels, limit)
            self._panel.scroll_vertical = self._last_position
