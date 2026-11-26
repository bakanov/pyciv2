"""Engine-facing atlas adapter using the shared typed crop calculations."""
from py4godot.classes import gdclass
from py4godot.classes.RefCounted import RefCounted
from py4godot.classes.core import Rect2i
from openciv3.atlas import crop_region


@gdclass
class SpriteAtlas(RefCounted):
    def region(self, layout: str, index: int, era: int, kind: str) -> Rect2i:
        x, y, width, height = crop_region(layout, index, era, kind)
        return Rect2i.new4(x, y, width, height)
