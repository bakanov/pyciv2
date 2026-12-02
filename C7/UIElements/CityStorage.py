"""Draw city food or production storage with the original Civ III icons."""
from math import ceil, sqrt

from openciv3.godot_media import load_texture
from py4godot.classes import gdclass
from py4godot.classes.Control import Control
from py4godot.classes.Label import Label
from py4godot.classes.Texture2D import Texture2D
from py4godot.classes.core import Color, Rect2


@gdclass
class CityStorage(Control):
    stores_food: bool = False
    _capacity: int = 0
    _stored: int = 0
    _retained: int = 0
    _loss: int = 0
    _icons: tuple[Texture2D, Texture2D, Texture2D] | None = None

    def show_amount(self, capacity: int, stored: int, retained: int, loss: int) -> None:
        self._capacity = capacity
        self._stored = min(stored, capacity)
        self._retained = min(retained, self._stored)
        self._loss = min(loss, self._stored)
        if self.stores_food:
            label = self.get_node('GranaryLabel')
            if isinstance(label, Label):
                label.visible = self._retained > 0
        if capacity and self._icons is None:
            if self.stores_food:
                self._icons = (load_texture('icons.empty_food'), load_texture('icons.full_food'),
                               load_texture('icons.no_food'))
            else:
                self._icons = (load_texture('icons.empty_shield'), load_texture('icons.shield'),
                               load_texture('icons.wasted_shield'))
        if capacity:
            noun = 'food' if self.stores_food else 'shields'
            self.tooltip_text = f'{stored} of {capacity} {noun} stored'
            if self._retained:
                self.tooltip_text += f' · Granary holds {self._retained}'
            if loss:
                self.tooltip_text += f' · Losing {loss} per turn'
        else:
            self.tooltip_text = 'No fixed production cost'
        self.queue_redraw()

    def _exit_tree(self) -> None:
        self._icons = None

    def _draw(self) -> None:
        width, height = self.size.x, self.size.y
        icons = self._icons
        if icons is None or not self._capacity or width <= 0 or height <= 0:
            return
        if not self._retained:
            self._draw_slots(icons, self._capacity, self._stored, self._loss, 0, height)
            return
        label_height = 22
        box_height = (height - label_height) / 2
        regular_storage = self._stored - self._retained
        regular_loss = min(self._loss, regular_storage)
        self._draw_slots(icons, self._capacity - self._retained, regular_storage, regular_loss, 0, box_height)
        self._draw_slots(icons, self._retained, self._retained, self._loss - regular_loss,
                         box_height + label_height, box_height)

    def _draw_slots(self, icons: tuple[Texture2D, Texture2D, Texture2D], capacity: int, stored: int,
                    loss: int, top: float, height: float) -> None:
        if capacity <= 0 or height <= 0:
            return
        width = self.size.x
        # Scale the number of slots for unusually large scenario-defined costs.
        per_slot = max(1, ceil(capacity / 240))
        slots = ceil(capacity / per_slot)
        columns = min(slots, ceil(sqrt(slots * width / height)))
        rows = ceil(slots / columns)
        spacing = min(20.0, width / columns, height / rows)
        left = (width - spacing * columns) / 2
        top += (height - spacing * rows) / 2
        empty, filled, lost = icons
        white = Color.new4(1, 1, 1, 1)
        for index in range(slots):
            amount = index * per_slot
            x, y = left + index % columns * spacing, top + index // columns * spacing
            if amount >= stored:
                icon = empty
            else:
                icon = lost if amount >= stored - loss else filled
            size = icon.get_size()
            factor = max(0.0, spacing - 1) / max(size.x, size.y)
            w, h = size.x * factor, size.y * factor
            self.draw_texture_rect(icon, Rect2.new4(x + (spacing - w) / 2, y + (spacing - h) / 2, w, h), False, white)
