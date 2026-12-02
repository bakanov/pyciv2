from pathlib import Path
from tempfile import TemporaryDirectory

from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from openciv3.godot_media import clear_textures, load_texture
from openciv3.media import MediaCatalog
from openciv3.runtime import services
from openciv3.settings import Settings


@gdclass
class MediaSmoke(Node):
    _directory: TemporaryDirectory[str] | None = None

    def start_without_media(self) -> str:
        runtime = services()
        root = runtime.settings.civ3_root
        if root is None or not runtime.media.classic_available(root):
            return ''
        self._directory = TemporaryDirectory(prefix='openciv3-media-smoke-')
        path = Path(self._directory.name)
        settings = Settings(path / 'C7.ini')
        settings.set('locations', 'civ3InstallDir', str(path))
        settings.set('locations', 'useStandaloneMode', True)
        runtime.settings = settings
        runtime.media = MediaCatalog(runtime.project, settings)
        clear_textures()
        return str(root)

    def run(self) -> bool:
        button = load_texture("ui.button.inactive")
        barricade = load_texture('terrain_improvements.barricade')
        return (button.get_width() == 20 and button.get_height() == 20
                and barricade.get_width() == 128 and barricade.get_height() == 64)

    def _exit_tree(self) -> None:
        if self._directory is not None:
            self._directory.cleanup()
