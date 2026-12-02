from py4godot.classes import gdclass
from py4godot.classes.BaseButton import BaseButton
from py4godot.classes.BoxContainer import BoxContainer
from py4godot.classes.HBoxContainer import HBoxContainer
from py4godot.classes.VBoxContainer import VBoxContainer
from py4godot.classes.Label import Label
from py4godot.classes.TextureRect import TextureRect
from py4godot.classes.Control import LayoutPreset, MouseFilter, SizeFlags
from py4godot.classes.Texture2D import Texture2D
from openciv3.godot_media import load_optional_texture


@gdclass
class Civ3MenuButton(BaseButton):
    Text: str = ""
    FontSize: int = 14
    textPosition: int = 1
    _label: Label
    _icon: TextureRect
    _box: BoxContainer
    _textures: dict[str, Texture2D | None]
    _hovered: bool = False
    _visual_state: str | None = None

    def _ready(self) -> None:
        self._textures = {state: load_optional_texture("ui.button." + state)
                          for state in ("inactive", "hover", "pressed")}
        self._label = Label.new()
        self._label.text = self.Text
        self._label.add_theme_font_size_override("font_size", self.FontSize)
        self._label.mouse_filter = MouseFilter.MOUSE_FILTER_PASS
        self._label.size_flags_vertical = SizeFlags.SIZE_SHRINK_CENTER
        self._label.size_flags_horizontal = SizeFlags.SIZE_SHRINK_CENTER
        self._icon = TextureRect.new()
        self._icon.mouse_filter = MouseFilter.MOUSE_FILTER_PASS
        self._icon.size_flags_vertical = SizeFlags.SIZE_SHRINK_CENTER
        self._icon.size_flags_horizontal = SizeFlags.SIZE_SHRINK_CENTER
        self._box = VBoxContainer.new() if self.textPosition in (2, 3) else HBoxContainer.new()
        self._box.alignment = 2 if self.textPosition == 0 else 0
        self._box.mouse_filter = MouseFilter.MOUSE_FILTER_PASS
        self.add_child(self._box)
        self._box.set_anchors_and_offsets_preset(LayoutPreset.PRESET_FULL_RECT)
        if self.textPosition in (0, 2):
            self._box.add_child(self._label)
            self._box.add_child(self._icon)
        else:
            self._box.add_child(self._icon)
            self._box.add_child(self._label)
        self._visual_state = None
        self.UpdateVisuals()
        self.custom_minimum_size = self._box.get_combined_minimum_size()
        self.mouse_entered.connect(self.on_mouse_entered)
        self.mouse_exited.connect(self.on_mouse_exited)
        self.pressed.connect(self.UpdateVisuals)
        self.toggled.connect(self.on_toggled)

    def set_label(self, text: str) -> None:
        self.Text = text
        self.UpdateVisuals()
        self.custom_minimum_size = self._box.get_combined_minimum_size()

    def on_mouse_entered(self) -> None:
        self._hovered = True
        self.UpdateVisuals()

    def on_mouse_exited(self) -> None:
        self._hovered = False
        self.UpdateVisuals()

    def on_toggled(self, enabled: bool) -> None:
        self.UpdateVisuals()

    def UpdateVisuals(self) -> None:
        # A pressed callback may run after another connection changes scenes.
        if not self._textures:
            return
        state, color = "inactive", "font_color"
        if self.toggle_mode and self.button_pressed:
            state, color = "pressed", "font_pressed_color"
        elif self._hovered:
            state, color = "hover", "font_hover_color"
        if state != self._visual_state:
            texture = self._textures[state]
            self._icon.visible = texture is not None
            if texture is not None:
                # The py4godot property setter keeps an extra reference on the Python wrapper.
                self._icon.call('set_texture', texture)
            self._visual_state = state
        self._label.text = self.Text
        self._label.add_theme_color_override("font_color", self.get_theme_color(color, "Button"))

    def _exit_tree(self) -> None:
        self.mouse_entered.disconnect(self.on_mouse_entered)
        self.mouse_exited.disconnect(self.on_mouse_exited)
        self.pressed.disconnect(self.UpdateVisuals)
        self.toggled.disconnect(self.on_toggled)
        self._textures.clear()
