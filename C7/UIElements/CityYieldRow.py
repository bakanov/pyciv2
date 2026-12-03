"""Draw a city's per-turn food or production breakdown."""
from Textures.godot_media import load_texture
from py4godot.classes import gdclass
from py4godot.classes.Control import Control
from py4godot.classes.core import Color, Rect2
from py4godot.classes.Texture2D import Texture2D


@gdclass
class CityYieldRow(Control):
    shows_food: bool = False
    _left: int = 0
    _right: int = 0
    _icons: tuple[Texture2D, ...] | None = None

    def show_yield(self, left: int, right: int) -> None:
        self._left, self._right = left, right
        if self._icons is None:
            keys = ('eaten_food', 'full_food', 'no_food') if self.shows_food else ('wasted_shield', 'good_shield')
            self._icons = tuple(load_texture(f'icons.{key}') for key in keys)
        if self.shows_food:
            self.tooltip_text = f'{left + right} food produced · {left} needed · {right:+d} per turn'
        else:
            self.tooltip_text = f'{left} shields lost · {right} usable shields per turn'
        self.queue_redraw()

    def _exit_tree(self) -> None:
        self._icons = None

    def _draw(self) -> None:
        icons = self._icons
        if icons is None:
            return
        width, height = self.size.x, self.size.y
        left = self._left + min(0, self._right)
        right = abs(self._right)
        groups = int(left > 0) + int(right > 0)
        if not groups or width <= 0 or height <= 0:
            return
        gap = 6 if groups == 2 else 0
        icon_size = min(20.0, height, (width - gap) / groups)
        if icon_size <= 0:
            return
        intervals = max(1, left + right - groups)
        step = min(icon_size, (width - gap - groups * icon_size) / intervals)
        y = (height - icon_size) / 2
        color = Color.new4(1, 1, 1, 1)
        for index in range(left):
            self.draw_texture_rect(icons[0], Rect2.new4(index * step, y, icon_size, icon_size), False, color)
        right_icon = icons[2] if self._right < 0 else icons[1]
        for index in range(right):
            x = width - icon_size - index * step
            self.draw_texture_rect(right_icon, Rect2.new4(x, y, icon_size, icon_size), False, color)
