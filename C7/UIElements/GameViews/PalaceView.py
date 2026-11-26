"""Lazy palace screen: retain placements while the current game is open."""
from typing import cast
from py4godot.classes import gdclass
from py4godot.classes.CenterContainer import CenterContainer
from py4godot.classes.TextureRect import TextureRect
from py4godot.classes.AcceptDialog import AcceptDialog
from openciv3.godot_media import load_texture
from openciv3.runtime import services


@gdclass
class PalaceView(CenterContainer):
    def ShowView(self) -> None:
        try:
            if services().settings.standalone:
                raise ValueError('Palace art requires Civilization III media.')
            background = cast(TextureRect, self.get_node('PalaceBG'))
            background.texture = load_texture('screens.palace.background')
            error = self.get_node('PalaceBG/PalaceBuildings').call('initialize')
            if error:
                raise ValueError(str(error))
            self.show()
        except (OSError, ValueError, LookupError) as error:
            dialog = cast(AcceptDialog, self.get_node('LoadError'))
            dialog.dialog_text = str(error)
            dialog.popup_centered()

    def close_report(self) -> None:
        self.get_node('PalaceBG/PalaceBuildings').call('clear_preview')
        self.hide()
