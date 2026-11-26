from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from openciv3.runtime import services
from openciv3.visibility import TileKnowledge
from openciv3.world_shape import Landform
from openciv3.world_size import WorldSize
from openciv3.world_generation import WorldSettings, generate_world
from openciv3.rules import RuleCatalog



@gdclass
class GeneratedTerrainSmoke(Node):
    def prepare(self) -> bool:
        game = services().pending_game
        assert game is not None
        size = WorldSize(16, 100, 'Render smoke', 60, 4, 4, 80)
        rules = RuleCatalog.from_scenarios(game.scenario.defaults, game.scenario.defaults)
        generated = generate_world(WorldSettings(size, 42, landform=Landform.CONTINENTS,
                                                  max_shape_attempts=1), rules)
        assert generated.complete
        world = generated.world
        assert len(world.starts) == 4
        assert any(t.resource >= 0 for t in world.tiles)
        game.scenario.rules = rules
        assert all(0 <= t.texture_file <= 8 and 0 <= t.texture_index < 81 for t in world.tiles)
        game.world = world
        game.scenario.world = world
        game.units.clear()
        game.cities.clear()
        game.ownership.clear()
        game.visibility = {p.civilization: TileKnowledge() for p in game.players}
        game.visibility[game.human_player].observe(world, {(t.x, t.y) for t in world.tiles})
        return True
