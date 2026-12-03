from py4godot.classes import gdclass
from py4godot.classes.CheckBox import CheckBox
from Textures.godot_media import load_optional_texture


@gdclass
class Civ3Checkbox(CheckBox):
    Text: str = ""
    FontSize: int = 14

    def _ready(self) -> None:
        self.flat = True
        self.add_theme_font_size_override("font_size", self.FontSize)
        # The scene theme owns the empty styles. Creating them through py4godot
        # leaves wrappers referencing freed resources after scene transitions.
        self.apply_icon("checked", "pressed")
        self.apply_icon("unchecked", "inactive")
        self.mouse_entered.connect(self.on_mouse_entered)
        self.mouse_exited.connect(self.on_mouse_exited)
        self.UpdateVisuals()

    def set_label(self, text: str) -> None:
        self.Text = text
        self.UpdateVisuals()

    def UpdateVisuals(self) -> None:
        self.text = self.Text

    def on_mouse_entered(self) -> None:
        self.apply_icon("unchecked", "hover")

    def on_mouse_exited(self) -> None:
        self.apply_icon("unchecked", "inactive")

    def apply_icon(self, name: str, state: str) -> None:
        texture = load_optional_texture("ui.checkbox." + state)
        if texture is not None:
            self.add_theme_icon_override(name, texture)

    def _exit_tree(self) -> None:
        self.mouse_entered.disconnect(self.on_mouse_entered)
        self.mouse_exited.disconnect(self.on_mouse_exited)
