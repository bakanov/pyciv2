from dataclasses import replace
from tempfile import TemporaryDirectory
from pathlib import Path
from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from openciv3.cities import CityBuilding
from openciv3.game_state import GameState
from openciv3.scenario_model import ScenarioDefinition
from openciv3.runtime import services
from openciv3.settings import Settings
from openciv3.world import Overlay


@gdclass
class MapFixture(Node):
    _saved_visible: set[tuple[int, int]]
    _save_directory: TemporaryDirectory[str] | None = None
    _original_settings: Settings | None = None

    def prepare(self) -> bool:
        runtime = services()
        self._original_settings = runtime.settings
        self._save_directory = TemporaryDirectory(prefix='openciv3-smoke-autosaves-')
        settings_path = Path(self._save_directory.name) / 'C7.ini'
        settings_path.write_bytes(runtime.settings.path.read_bytes())
        settings = Settings(settings_path)
        if runtime.settings.civ3_root is not None:
            settings.set('locations', 'civ3InstallDir', str(runtime.settings.civ3_root))
        settings.set('locations', 'SaveFolder', str(Path(self._save_directory.name) / 'Saves'))
        runtime.settings = settings
        assert runtime.settings.civ3_root is not None
        root = runtime.settings.civ3_root / 'Conquests'
        definition = ScenarioDefinition.load(root / 'Scenarios/2 MP Rise of Rome.biq', root / 'conquests.biq')
        definition.select('Rome', 'Monarch')
        runtime.pending_game = GameState.from_scenario(definition)
        runtime.media.mod_paths = list(definition.options.mod_paths)
        return True

    def complete_spaceship(self) -> None:
        game = services().pending_game
        assert game is not None
        rules = game.scenario.rules
        part = replace(rules.buildings[0], name='Thruster', spaceship_part=0)
        game.scenario.rules = replace(rules, buildings=(*rules.buildings, part),
                                      global_rules=(replace(rules.global_rules[0], spaceship_parts=(1,)),))
        game.scenario.options = replace(game.scenario.options, victory_flags=2)
        capital = next(city for city in game.cities if city.owner == game.human_player and city.capital)
        capital.buildings.append(CityBuilding(len(rules.buildings), game.human_player))

    def _exit_tree(self) -> None:
        if self._save_directory is not None:
            assert self._original_settings is not None
            services().settings = self._original_settings
            self._save_directory.cleanup()

    def show_overlay_fixture(self) -> bool:
        game = services().pending_game
        assert game is not None
        city = next(city for city in game.cities if city.owner == game.human_player)
        flags = (Overlay.FORTRESS, Overlay.BARRICADE, Overlay.BARBARIAN_CAMP,
                 Overlay.POLLUTION, Overlay.CRATERS, Overlay(0))
        positions = [(city.x + dx, city.y + dy) for dx, dy in ((-4, -2), (0, -2), (4, -2), (-4, 2), (0, 2), (4, 2))]
        overrides = dict(zip(positions, flags))
        game.world = replace(game.world, tiles=tuple(
            replace(tile, overlays=overrides[tile.x, tile.y], ruin=int((tile.x, tile.y) == positions[-1]))
            if (tile.x, tile.y) in overrides else tile for tile in game.world.tiles))
        knowledge = game.visibility[game.human_player]
        knowledge.observe(game.world, knowledge.visible | set(positions))
        return True

    def dim_explored(self) -> None:
        game = services().pending_game
        assert game is not None
        knowledge = game.visibility[game.human_player]
        self._saved_visible = set(knowledge.visible)
        knowledge.visible.clear()

    def restore_sight(self) -> None:
        game = services().pending_game
        assert game is not None
        game.visibility[game.human_player].visible = self._saved_visible

    def borders_tinted(self) -> bool:
        import base64
        from py4godot.classes.Marshalls import Marshalls
        from openciv3.godot_media import load_border_texture
        texture = load_border_texture('NORTHWEST', False, 1)
        data = base64.b64decode(Marshalls.instance().raw_to_base64(texture.get_image().get_data()))
        colors = {data[i:i + 3] for i in range(0, len(data), 4) if data[i + 3] == 255}
        return bytes((236, 255, 0)) not in colors

    def city_atlas_valid(self) -> bool:
        from openciv3.godot_media import load_city_texture
        for era in range(4):
            for rank, walls in ((0, False), (1, False), (2, False), (0, True)):
                texture = load_city_texture(rank, era, walls)
                if texture.get_width() != 166 or texture.get_height() != 95:
                    return False
        return True
