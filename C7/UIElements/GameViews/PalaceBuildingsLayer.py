"""Godot input and rendering for the typed palace placement model."""
from typing import Callable
from py4godot.classes import gdclass
from py4godot.classes.TextureRect import TextureRect
from py4godot.classes.TextureButton import TextureButton
from py4godot.classes.Texture2D import Texture2D
from py4godot.classes.InputEvent import InputEvent
from py4godot.classes.InputEventMouseButton import InputEventMouseButton
from py4godot.classes.InputEventMouseMotion import InputEventMouseMotion
from py4godot.classes.core import Vector2, Color, Rect2
from openciv3.godot_media import load_descriptor
from openciv3.media import TextureSpec
from openciv3.palace import PalaceState, load_palace
from openciv3.runtime import services


@gdclass
class PalaceBuildingsLayer(TextureRect):
    _state: PalaceState | None = None
    _textures: dict[str, Texture2D]
    _connections: list[tuple[TextureButton, Callable[[], None]]]

    def _ready(self) -> None:
        self._textures = {}
        self._connections = []
        self.mouse_exited.connect(self.clear_preview)

    def initialize(self) -> str:
        try:
            self._initialize_state()
            return ''
        except (OSError, ValueError, LookupError) as error:
            return str(error)

    def _initialize_state(self) -> None:
        if self._state is not None:
            return
        runtime = services()
        state = PalaceState(load_palace(runtime.media.resolve('Text/PalaceView.txt'),
                                       runtime.settings.get('locations', 'scenarioEncoding', 'cp1252')))
        # Resolve all switch art before publishing any controls.
        for culture in state.cultures:
            for path in (culture.normal, culture.hover, culture.pressed):
                self._texture(path)
        self._state = state
        container = self.get_node('SwitchButtonContainer')
        for culture in state.cultures:
            button = TextureButton.new()
            button.name = culture.name
            button.texture_normal = self._texture(culture.normal)
            button.texture_hover = self._texture(culture.hover)
            button.texture_pressed = self._texture(culture.pressed)
            button.toggle_mode = True
            callback = self._activate_callback(culture.name)
            button.pressed.connect(callback)
            self._connections.append((button, callback))
            container.add_child(button)
        self.activate(state.active)

    def _activate_callback(self, name: str) -> Callable[[], None]:
        def callback() -> None:
            self.activate(name)
        return callback

    def activate(self, name: str) -> None:
        assert self._state is not None
        self._state.activate(name)
        for button, _ in self._connections:
            button.set_pressed_no_signal(str(button.name) == name)
        self.queue_redraw()

    def _texture(self, path: str) -> Texture2D:
        if path not in self._textures:
            self._textures[path] = load_descriptor(TextureSpec(path, shadows=False), services().media)
        return self._textures[path]

    def _texture_size(self, path: str) -> tuple[int, int]:
        texture = self._texture(path)
        return texture.get_width(), texture.get_height()

    def _draw(self) -> None:
        if self._state is None:
            return
        for building in self._state.layers():
            self.draw_texture(self._texture(building.texture), Vector2.new3(building.x, building.y))
        pending = self._state.pending
        if pending is not None:
            self.draw_texture(self._texture(pending.texture), Vector2.new3(pending.x, pending.y),
                              Color.new4(1, 1, 1, 0.45))
        self.draw_rect(Rect2.new4(0, 0, self.size.x, self.size.y), Color.new4(0, 0, 0, 1), False, 1)
        self.draw_rect(Rect2.new4(1, 1, self.size.x - 2, self.size.y - 2), Color.new4(1, 1, 1, 1), False, 1)

    def _gui_input(self, event: InputEvent) -> None:
        if self._state is None:
            return
        if isinstance(event, InputEventMouseMotion):
            self._state.hover(event.position.x, event.position.y, self._texture_size)
            self.queue_redraw()
        elif isinstance(event, InputEventMouseButton) and event.pressed and event.button_index == 1:
            self._state.place()
            self.queue_redraw()

    def clear_preview(self) -> None:
        if self._state is not None:
            self._state.pending = None
            self.queue_redraw()

    def placed_count(self) -> int:
        return len(self._state.assigned) if self._state is not None else 0

    def pending_index(self) -> int:
        return self._state.pending.index if self._state is not None and self._state.pending is not None else -1

    def _exit_tree(self) -> None:
        self.mouse_exited.disconnect(self.clear_preview)
        for button, callback in self._connections:
            button.pressed.disconnect(callback)
        self._connections.clear()
        self._textures.clear()
