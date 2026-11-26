"""Map overview that respects the human player's explored terrain."""
from typing import cast

from py4godot.classes import gdclass
from py4godot.classes.Control import Control
from py4godot.classes.Image import Format, Image
from py4godot.classes.ImageTexture import ImageTexture
from py4godot.classes.InputEvent import InputEvent
from py4godot.classes.InputEventMouseButton import InputEventMouseButton
from py4godot.classes.InputEventMouseMotion import InputEventMouseMotion
from py4godot.classes.core import Color, Rect2

from openciv3.border_render import player_colors
from openciv3.godot_media import image_from_pixels, load_player_rgb
from openciv3.runtime import services

_TERRAIN = ('a9a9a9', 'bdb76b', '8fbc8f', 'd3d3d3', 'add8e6', 'c0c0c0',
            'bc8f8f', '8fbc8f', '5f9ea0', '778899', '696969', 'b0c4de', '4682b4', '4169e1')
_PALETTE = tuple(bytes.fromhex(value) for value in _TERRAIN)


@gdclass
class PythonMiniMap(Control):
    _image: ImageTexture | None = None
    _source_image: Image | None = None
    _pixel_size: tuple[int, int] | None = None
    _elapsed: float = 1.0
    _view: Rect2 | None = None
    _view_values: tuple[float, float, float, float] | None = None
    _last_pixels: bytes = b''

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
        game = services().pending_game
        if game is None:
            return
        world = game.world
        known = game.visibility[game.human_player].known
        cities = {(city.x, city.y): city.owner for city in game.cities if city.size}
        owners = {city.id: city.owner for city in game.cities}
        palette = {owner: load_player_rgb(color) for owner, color in player_colors(game.players).items()}
        pixels = bytearray(world.width * world.height * 3)
        for tile in world.tiles:
            point = (tile.x, tile.y)
            if point not in known:
                continue
            color = _PALETTE[tile.overlay_terrain]
            owner = owners.get(game.ownership.get(point, -1))
            if point in cities:
                color = b'\xff\xff\xff'
            elif owner is not None and owner in palette:
                color = bytes((3 * a + b) // 4 for a, b in zip(palette[owner], color, strict=True))
            offset = (tile.y * world.width + tile.x // 2 * 2) * 3
            pixels[offset:offset + 6] = color * 2
        packed = bytes(pixels)
        size = (world.width, world.height)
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
        self.draw_texture_rect(self._image, area, False)
        view = self._view
        if view is None:
            return
        gold = Color.new4(1, 0.85, 0.45, 1)
        game = services().pending_game
        if game is None:
            return
        for dx in (-1, 0, 1) if game.world.wrap_x else (0,):
            for dy in (-1, 0, 1) if game.world.wrap_y else (0,):
                rect = Rect2.new4((view.position.x + dx) * width, (view.position.y + dy) * height,
                                  min(1, view.size.x) * width, min(1, view.size.y) * height)
                if rect.intersects(area):
                    self.draw_rect(rect, gold, False, 1)

    def _gui_input(self, event: InputEvent) -> None:
        if isinstance(event, InputEventMouseButton) and event.button_index == 1 and event.pressed:
            point = event.position
        elif isinstance(event, InputEventMouseMotion) and event.button_mask & 1:
            point = event.position
        else:
            return
        game = services().pending_game
        if game is None:
            return
        y = min(game.world.height - 1, max(0, int(point.y * game.world.height / self.size.y)))
        column = min(game.world.width // 2 - 1, max(0, int(point.x * (game.world.width // 2) / self.size.x)))
        self.get_node('../../Map').call('center_tile', column * 2 + y % 2, y)
        self.accept_event()
