from py4godot.classes import gdclass
from py4godot.classes.TextureRect import TextureRect
from Textures.godot_media import load_optional_texture


@gdclass
class Civ3TextureRect(TextureRect):
    textureConfigKey: str = ""

    def _ready(self) -> None:
        if self.textureConfigKey:
            texture = load_optional_texture(self.textureConfigKey)
            if texture is not None:
                # The typed py4godot setter retains the texture on scripted controls.
                self.call('set_texture', texture)
