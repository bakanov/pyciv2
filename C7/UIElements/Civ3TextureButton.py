from py4godot.classes import gdclass
from py4godot.classes.TextureButton import TextureButton
from openciv3.godot_media import load_optional_texture


@gdclass
class Civ3TextureButton(TextureButton):
    textureConfigKey: str = ""

    def _ready(self) -> None:
        if self.textureConfigKey:
            normal = load_optional_texture(self.textureConfigKey + ".normal")
            hover = load_optional_texture(self.textureConfigKey + ".hover")
            pressed = load_optional_texture(self.textureConfigKey + ".pressed")
            if normal is not None:
                self.texture_normal = normal
            if hover is not None:
                self.texture_hover = hover
            if pressed is not None:
                self.texture_pressed = pressed
