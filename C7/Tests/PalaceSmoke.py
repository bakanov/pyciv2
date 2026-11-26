from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from openciv3.runtime import services


@gdclass
class PalaceSmoke(Node):
    def standalone(self, enabled: bool) -> None:
        # MapFixture owns these isolated preferences; do not persist user settings.
        services().settings.set('locations', 'useStandaloneMode', enabled)
