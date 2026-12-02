from py4godot.classes import gdclass
from py4godot.classes.TextureButton import TextureButton
from openciv3.godot_media import set_button_textures


@gdclass
class Civ3TextureButton(TextureButton):
    textureConfigKey: str = ""

    def _ready(self) -> None:
        if self.textureConfigKey:
            set_button_textures(self, self.textureConfigKey)
