from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from openciv3.godot_media import clear_textures, load_texture
from openciv3.runtime import services


@gdclass
class MediaSmoke(Node):
    def run(self) -> bool:
        catalog = services().media
        # Resolve a shipped PNG through the packaged-assets fallback, then crop it.
        catalog.textures["_smoke_png"] = {"path": "../title.png", "crop_region": [0, 0, 8, 8]}
        try:
            png = load_texture("_smoke_png")
            pcx = load_texture("ui.button.inactive")
            return png.get_width() == 8 and png.get_height() == 8 and pcx.get_width() == 20 and pcx.get_height() == 20
        finally:
            del catalog.textures["_smoke_png"]
            clear_textures()
