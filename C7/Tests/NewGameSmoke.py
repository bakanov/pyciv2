from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from openciv3.new_game import PlayerSelection, generate_new_game
from openciv3.runtime import services
from openciv3.scenario_model import ScenarioDefinition
from openciv3.world_generation import WorldSettings
from openciv3.world_shape import Landform
from openciv3.world_size import WorldSize


@gdclass
class NewGameSmoke(Node):
    def prepare(self) -> bool:
        runtime = services()
        assert runtime.settings.civ3_root is not None
        path = runtime.settings.civ3_root / 'Conquests/conquests.biq'
        definition = ScenarioDefinition.load(path, path)
        human = next(c for c in definition.playable if 'Expansionist' in c.traits)
        settings = WorldSettings(WorldSize(16, 100, 'Native setup', 60, 8, 4, 80), 42,
                                 landform=Landform.CONTINENTS, max_shape_attempts=1)
        selection = PlayerSelection(human.name, definition.difficulties[2].name,
                                    ('Random', 'Random', 'Random'))
        game = generate_new_game(definition, settings, selection)
        assert len(game.world.starts) == 4
        assert len([u for u in game.units if u.owner == game.human_player]) == 3
        game.validate()
        runtime.pending_game = game
        runtime.pending_controller = None
        runtime.media.mod_paths = list(definition.options.mod_paths)
        return True

    def configure_quick_start(self, broken: bool) -> None:
        runtime = services()
        root = runtime.media.settings.civ3_root
        assert root is not None
        runtime.settings.set('locations', 'civ3InstallDir', '/nonexistent/openciv3-rules' if broken else str(root))
        runtime.settings.set('LastGame', 'WorldSize', 'Default')
        # Exercise detection on the original rules with no forced code page.
        runtime.settings.set('locations', 'scenarioEncoding', '')
        runtime.settings.set('LastGame', 'Landform', 'Pangaea')
        runtime.settings.set('LastGame', 'OceanCoverage', 'Percent_60')
        runtime.settings.set('LastGame', 'Opponents', 'Random|NONE|NONE|NONE|NONE|NONE|NONE')
        runtime.settings.set('Rules', 'AllowConquestVictory', False)

    def check_dawn_message(self, message: str) -> bool:
        game = services().pending_game
        assert game is not None
        player = game.players[game.human_player]
        civilization = game.scenario.civilizations[player.civilization]
        assert civilization.name in message
        assert civilization.leader in message
        assert game.scenario.options.calendar.display(game.turn) in message
        assert all(trait in message for trait in civilization.traits)
        assert all(game.scenario.rules.technologies[index].name in message for index in player.known_technologies)
        return True

    def check_custom_setup(self) -> bool:
        runtime = services()
        game = runtime.pending_game
        assert game is not None
        assert game.seed == 42
        assert len([p for p in game.players if p.included and not p.barbarian]) == 1
        assert runtime.settings.get('LastGame', 'Landform') == 'Pangaea'
        assert runtime.settings.get('LastGame', 'OceanCoverage') == 'Percent_60'
        assert runtime.settings.get('LastGame', 'Age') == 'Billion_4'
        assert not runtime.settings.boolean('Rules', 'AllowConquestVictory')
        from openciv3.settings import Settings
        persisted = Settings(runtime.settings.path)
        assert persisted.get('LastGame', 'Landform') == 'Pangaea'
        assert persisted.get('LastGame', 'Civilization') == game.scenario.selected_civilization
        assert runtime.pending_setup is None
        game.validate()
        return True
