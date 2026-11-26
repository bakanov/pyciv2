from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from openciv3.godot_media import clear_textures, load_unit_frame


@gdclass
class UnitMediaSmoke(Node):
    def run(self) -> bool:
        try:
            frame = load_unit_frame('Tank')
            assert frame.width == 73 and frame.height == 60
            assert frame.base.get_width() == frame.width
            assert frame.clothing.get_height() == frame.height
            assert frame.base.get_image().get_data().size() == frame.width * frame.height * 4
            attack = load_unit_frame('Catapult', 'ATTACK1', 'NE', 1)
            idle = load_unit_frame('Catapult', 'DEFAULT', 'NE', 1)
            assert attack.base.get_image().get_data() != idle.base.get_image().get_data()
            assert load_unit_frame('Tank') is frame
            assert load_unit_frame('Tank', 'MISSING_TEST_ACTION') is frame
            clear_textures()
            assert load_unit_frame('Tank') is not frame
            return True
        finally:
            clear_textures()
