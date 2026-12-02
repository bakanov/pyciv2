import gc
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from openciv3.godot_media import clear_textures
from openciv3.media import MediaCatalog
from openciv3.runtime import services
from openciv3.settings import Settings


@gdclass
class ScenarioAssertions(Node):
    _settings_directory: TemporaryDirectory[str] | None = None

    def configure_classic_media(self) -> bool:
        runtime = services()
        configured = os.environ.get('CIV3_HOME')
        root = Path(configured).resolve() if configured else runtime.settings.civ3_root
        if root is None or not runtime.media.classic_available(root):
            return False
        self._settings_directory = TemporaryDirectory(prefix='openciv3-classic-scenario-')
        settings = Settings(Path(self._settings_directory.name) / 'C7.ini')
        settings.set('locations', 'civ3InstallDir', str(root))
        if (encoding := runtime.settings.scenario_encoding) is not None:
            settings.set('locations', 'scenarioEncoding', encoding)
        settings.set('locations', 'SaveFolder', self._settings_directory.name)
        settings.save()
        runtime.settings = settings
        runtime.media = MediaCatalog(runtime.project, settings)
        clear_textures()
        return True

    def _exit_tree(self) -> None:
        if self._settings_directory is not None:
            self._settings_directory.cleanup()

    def collect(self) -> None:
        gc.collect()

    def committed(self, civilization: str, difficulty: str) -> bool:
        game = services().pending_game
        if game is None:
            return False
        game.validate()
        scenario, players, units, cities = game.scenario, game.players, game.units, game.cities
        ownership, visibility = game.ownership, game.visibility
        revealed = {(tile.x, tile.y) for tile in game.world.tiles if tile.fog_of_war != 0}
        return (scenario is not None and scenario.selected_civilization == civilization
                and scenario.selected_difficulty == difficulty and players is not None
                and units is not None and len(units) == 251
                and cities is not None and len(cities) == 77
                and sum(city.size for city in cities) == 242
                and cities[0].name == "Roma"
                and game.diplomacy.membership == {1: 1, 3: 3, 6: 4, 8: 2}
                and game.diplomacy.locked_wars == {(1, 2), (3, 4)}
                and all(game.diplomacy.at_war(a, b) for a, b in ((1, 8), (8, 1), (3, 6), (6, 3)))
                and all(resident.tile_worked is not None or not scenario.rules.citizens[resident.citizen_type].default_citizen
                        for city in cities for resident in city.residents)
                and ownership is not None
                and visibility is not None
                and len(revealed) == 3679
                and all(revealed <= knowledge.known for knowledge in visibility.values())
                and all((unit.x, unit.y) in visibility[unit.owner].visible for unit in units)
                and all(ownership.get((city.x, city.y)) == city.id for city in cities if city.size > 0)
                and all(unit.hit_points > 0 for unit in units)
                and len([player for player in players if player.human]) == 1
                and all(scenario.civilizations[player.civilization].name == civilization
                        for player in players if player.human))

    def has_pending(self) -> bool:
        return services().pending_game is not None

    def load_path(self) -> str:
        return services().load_path
