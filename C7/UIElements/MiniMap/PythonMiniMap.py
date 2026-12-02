"""Map overview that respects the human player's explored terrain."""
from colorsys import hsv_to_rgb, rgb_to_hsv
from typing import cast

from py4godot.classes import gdclass
from py4godot.classes.Control import Control
from py4godot.classes.Image import Format, Image
from py4godot.classes.ImageTexture import ImageTexture
from py4godot.classes.InputEvent import InputEvent
from py4godot.classes.InputEventMouseButton import InputEventMouseButton
from py4godot.classes.InputEventMouseMotion import InputEventMouseMotion
from py4godot.classes.core import Callable, Color, Rect2, Vector2

from openciv3.border_render import player_colors
from openciv3.godot_media import image_from_pixels, load_player_rgb
from openciv3.hydrology import is_water
from openciv3.runtime import services

_TERRAIN = ('a9a9a9', 'bdb76b', '8fbc8f', 'd3d3d3', 'add8e6', 'c0c0c0',
            'bc8f8f', '8fbc8f', '5f9ea0', '778899', '696969', 'b0c4de', '4682b4', '4169e1')
_PALETTE = tuple(bytes.fromhex(value) for value in _TERRAIN)
_WATER = bytes.fromhex('4682b4')


def _saturated_color(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    hue, _, value = rgb_to_hsv(*(channel / 255 for channel in rgb))
    red, green, blue = hsv_to_rgb(hue, 1, value)
    return round(red * 255), round(green * 255), round(blue * 255)


@gdclass
class PythonMiniMap(Control):
    _dragging: bool = False
    _image: ImageTexture | None = None
    _source_image: Image | None = None
    _pixel_size: tuple[int, int] | None = None
    _elapsed: float = 1.0
    _view: Rect2 | None = None
    _view_values: tuple[float, float, float, float] | None = None
    _last_pixels: bytes = b''

    def _ready(self) -> None:
        self.get_window().connect('focus_exited', Callable.create(self, 'cancel_drag'))

    def cancel_drag(self) -> None:
        self._dragging = False

    def _process(self, delta: float) -> None:
        self._elapsed += delta
        if self._elapsed >= 0.35:
            self._elapsed = 0
            self.refresh()
        view = cast(Rect2, self.get_node('../../Map').call('minimap_view'))
        values = (view.position.x, view.position.y, view.size.x, view.size.y)
        if values != self._view_values:
            self._view = view
            self._view_values = values
            self.queue_redraw()

    def refresh(self) -> None:
        runtime = services()
        game = runtime.pending_game
        if game is None:
            return
        world = game.world
        knowledge = runtime.map_knowledge(game)
        cities = {(city.x, city.y) for city in game.cities if city.size}
        owners = {city.id: city.owner for city in game.cities}
        palette = {owner: _saturated_color(load_player_rgb(color))
                   for owner, color in player_colors(game.players).items()}
        size = (world.width, (world.height + 1) // 2)
        pixels = bytearray(size[0] * size[1] * 3)
        for tile in world.tiles:
            point = (tile.x, tile.y)
            known = point in knowledge.known
            if not known and point not in knowledge.frontier:
                continue
            if is_water(tile):
                color = _WATER
            elif point in cities:
                color = b'\xff\xff\xff'
            else:
                terrain = knowledge.known_terrain.get(point, tile.overlay_terrain)
                color = _PALETTE[terrain]
                owner = owners.get(game.ownership.get(point, -1))
                if owner is not None and owner in palette:
                    color = bytes((3 * a + b) // 4 for a, b in zip(palette[owner], color, strict=True))
            if not known:
                color = bytes(channel // 2 for channel in color)
            # Odd and even rows occupy alternating columns of the same image row.
            offset = (tile.y // 2 * world.width + tile.x) * 3
            pixels[offset:offset + 3] = color
        packed = bytes(pixels)
        if size == self._pixel_size and packed == self._last_pixels:
            return
        image = image_from_pixels(*size, Format.FORMAT_RGB8, packed, reuse=self._source_image)
        if self._image is None or size != self._pixel_size:
            self._image = ImageTexture.create_from_image(image)
        else:
            self._image.update(image)
        self._source_image = image
        self._pixel_size = size
        self._last_pixels = packed
        self.queue_redraw()

    def _exit_tree(self) -> None:
        self._image = self._source_image = None
        self._pixel_size = None
        self._last_pixels = b''

    def _draw(self) -> None:
        if self._image is None:
            return
        width, height = self.size.x, self.size.y
        area = Rect2.new4(0, 0, width, height)
        self.draw_texture_rect(self._image, area, False, Color.new4(1, 1, 1, 1))
        view = self._view
        if view is None:
            return
        game = services().pending_game
        if game is None:
            return
        left, top = view.position.x, view.position.y
        span_x, span_y = view.size.x, view.size.y
        if span_x >= 1 and (game.world.wrap_x or (left <= 0 and left + span_x >= 1)):
            left, span_x = 0, 1
        if span_y >= 1 and (game.world.wrap_y or (top <= 0 and top + span_y >= 1)):
            top, span_y = 0, 1
        white = Color.new4(1, 1, 1, 1)
        for dx in (-1, 0, 1) if game.world.wrap_x and span_x < 1 else (0,):
            for dy in (-1, 0, 1) if game.world.wrap_y and span_y < 1 else (0,):
                self._draw_view_edges((left + dx) * width, (top + dy) * height,
                                      (left + dx + span_x) * width, (top + dy + span_y) * height,
                                      width, height, white)

    def _draw_view_edges(self, left: float, top: float, right: float, bottom: float,
                         width: float, height: float, color: Color) -> None:
        if right <= 0 or left >= width or bottom <= 0 or top >= height:
            return
        # Clip each edge so a viewport crossing a seam has no line at the seam.
        for x in (left, right):
            if 0 <= x <= width:
                x = min(width - 0.5, max(0.5, x))
                self.draw_line(Vector2.new3(x, max(0, top)), Vector2.new3(x, min(height, bottom)), color, 1)
        for y in (top, bottom):
            if 0 <= y <= height:
                y = min(height - 0.5, max(0.5, y))
                self.draw_line(Vector2.new3(max(0, left), y), Vector2.new3(min(width, right), y), color, 1)

    def _gui_input(self, event: InputEvent) -> None:
        if isinstance(event, InputEventMouseButton) and event.button_index == 1:
            self._dragging = event.pressed
            self.accept_event()
        elif not isinstance(event, InputEventMouseMotion):
            return
        if not self._dragging:
            return
        game = services().pending_game
        if game is None:
            return
        point = event.position
        width, height = game.world.width, game.world.height
        x = min(width - 1, max(0, int(point.x * width / self.size.x)))
        row = min((height - 1) // 2, max(0, int(point.y * ((height + 1) // 2) / self.size.y)))
        y = min(height - 1, row * 2 + x % 2)
        self.get_node('../../Map').call('center_tile', x // 2 * 2 + y % 2, y)
        self.accept_event()
