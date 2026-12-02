from dataclasses import replace
from tempfile import TemporaryDirectory
from pathlib import Path
from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from py4godot.classes.core import Vector2
from openciv3.cities import CityBuilding
from openciv3.city_lifecycle import destroy_city, raze_cities
from openciv3.city_production import create_city_unit
from openciv3.game_state import GameState
from openciv3.godot_media import set_scenario_media
from openciv3.history import record_player_history
from openciv3.hydrology import is_water
from openciv3.scenario_model import CITY_ELIMINATION, VICTORY_POINT_SCORING, WONDER_VICTORY, ScenarioDefinition
from openciv3.savegame import load
from openciv3.runtime import services
from openciv3.settings import Settings
from openciv3.unit_lifecycle import remove_units
from openciv3.unit_movement import board_transport
from openciv3.victory import CULTURAL_VICTORY, VictoryKind, check_victory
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
        settings.set('Preferences', 'PromptForResearch', False)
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

    def enable_unit_animations(self) -> None:
        services().settings.set('Preferences', 'AnimateUnits', True)

    def stage_unexplored_port(self) -> Vector2:
        game = services().pending_game
        assert game is not None
        known = game.visibility[game.human_player].known
        city = next(city for city in game.cities if city.size and (city.x, city.y) not in known
                    and (center := game.world.tile_at(city.x, city.y)) is not None
                    and any(is_water(tile) for tile in game.world.neighbors(center)))
        prototypes = game.scenario.rules.units
        galley = create_city_unit(game, city, next(i for i, unit in enumerate(prototypes) if unit.name == 'Galley'))
        worker = create_city_unit(game, city, next(i for i, unit in enumerate(prototypes) if unit.name == 'Worker'))
        board_transport(game, worker, galley)
        return Vector2.new3(city.x, city.y)

    def explored_tiles(self) -> int:
        game = services().pending_game
        assert game is not None
        return len(game.visibility[game.human_player].known)

    def observer_save_path(self) -> str:
        assert self._save_directory is not None
        return str(Path(self._save_directory.name) / 'observed.c7py')

    def check_observer_save(self) -> bool:
        game = services().pending_game
        assert game is not None
        saved = load(Path(self.observer_save_path())).game
        owner = game.human_player
        return (game.observer_mode and not saved.observer_mode
                and saved.human_player == owner and saved.players[owner].human
                and saved.visibility[owner] == game.visibility[owner])

    def prepare_time_limit(self) -> None:
        game = services().pending_game
        assert game is not None
        game.game_over = False
        game.winner = None
        game.scenario.options = replace(game.scenario.options, victory_flags=0, turn_limit=game.turn + 1)
        for player in game.players:
            player.has_played_current_turn = player.civilization != game.human_player

    def defeat_player_for_report(self) -> int:
        game = services().pending_game
        assert game is not None
        owner = game.human_player
        score = record_player_history(game, owner)
        assert score is not None
        remaining, *other = [city for city in game.cities if city.owner == owner]
        raze_cities(game, other)
        remove_units(game, [unit for unit in game.units if unit.owner == owner])
        assert destroy_city(game, remaining).defeated == (owner,)
        flags = 1 | 8 | CULTURAL_VICTORY | CITY_ELIMINATION | VICTORY_POINT_SCORING | WONDER_VICTORY
        game.scenario.options = replace(game.scenario.options, victory_flags=flags, turn_limit=game.turn)
        assert check_victory(game) is not None
        return score.score

    def stage_pacific_allied_victory(self) -> None:
        runtime = services()
        assert runtime.settings.civ3_root is not None
        root = runtime.settings.civ3_root / 'Conquests'
        definition = ScenarioDefinition.load(root / 'Conquests/9 WWII in the Pacific.biq', root / 'conquests.biq')
        definition.select('United States', 'Monarch')
        game = GameState.from_scenario(definition)
        game.turn = 1  # The United States sits out turn zero.
        game.year = definition.options.calendar.date(game.turn).year
        points = definition.victory_point_rules
        assert points is not None
        game.players[game.human_player].victory_points = points.limit
        for player in game.players:
            player.has_played_current_turn = player.civilization != game.human_player
        runtime.pending_game = game
        set_scenario_media(definition.options.mod_paths)

    def allied_victory_recorded(self) -> bool:
        game = services().pending_game
        assert game is not None
        winner = game.winner
        return (winner is not None and winner.kind is VictoryKind.VICTORY_POINTS
                and game.scenario.civilizations[winner.owner].name == 'China')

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

    def dim_tile(self, x: int, y: int) -> None:
        game = services().pending_game
        assert game is not None
        knowledge = game.visibility[game.human_player]
        self._saved_visible = set(knowledge.visible)
        knowledge.visible.remove((x, y))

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
