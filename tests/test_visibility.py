from dataclasses import replace
from pathlib import Path
import unittest

from openciv3.game_state import GameState
from openciv3.json_rules import decode_rule_catalog, records
from openciv3.standalone import load_ruleset
from openciv3.tile_info import tile_information
from openciv3.unit_rules import UnitAbility
from openciv3.units import Unit
from openciv3.visibility import TileKnowledge, unit_sight, update_visibility
from openciv3.world import Overlay
import test_borders
import test_game_state
import test_units


def terrain_at(world, x, y, terrain):
    return replace(world, tiles=tuple(replace(tile, overlay_terrain=terrain, base_terrain=terrain)
                                    if (tile.x, tile.y) == (x, y) else tile for tile in world.tiles))


class VisibilityTests(unittest.TestCase):
    def test_flat_ground_and_radar_square(self) -> None:
        world = test_borders.world_map()
        center = world.tile_at(10, 10)
        self.assertEqual(len(unit_sight(world, center)), 9)
        self.assertEqual(len(unit_sight(world, center, radar=True)), 25)
        self.assertIn((10, 6), unit_sight(world, center, radar=True))
        self.assertEqual(unit_sight(world, center, radar=True, radar_radius=0), {(10, 10)})

    def test_hills_visible_over_plains_but_blocked_by_forest(self) -> None:
        world = terrain_at(test_borders.world_map(), 10, 6, 5)
        self.assertIn((10, 6), unit_sight(world, world.tile_at(10, 10)))
        blocked = terrain_at(world, 10, 8, 7)
        self.assertNotIn((10, 6), unit_sight(blocked, blocked.tile_at(10, 10)))
        mountain = terrain_at(blocked, 10, 6, 6)
        self.assertIn((10, 6), unit_sight(mountain, mountain.tile_at(10, 10)))

    def test_water_and_high_ground_extend_sight(self) -> None:
        world = terrain_at(test_borders.world_map(), 10, 8, 11)
        self.assertIn((10, 6), unit_sight(world, world.tile_at(10, 10)))
        world = terrain_at(test_borders.world_map(), 10, 10, 5)
        self.assertIn((10, 6), unit_sight(world, world.tile_at(10, 10)))
        world = terrain_at(world, 10, 8, 7)
        self.assertNotIn((10, 6), unit_sight(world, world.tile_at(10, 10)))

    def test_json_height_changes_active_sight(self) -> None:
        root = load_ruleset(Path(__file__).resolve().parents[1] / 'C7')
        hills = next(row for row in records(root, 'terrainTypes') if row['key'] == 'hills')
        hills['height'] = 0
        rules = decode_rule_catalog(root)
        world = terrain_at(test_borders.world_map(), 10, 10, 5)
        unit = Unit(0, 0, 1, 1, 'Unit', 10, 10, 10, 10, 1, 3, 1.0)
        knowledge = {1: TileKnowledge()}
        update_visibility(world, [], [unit], rules, {}, knowledge)
        self.assertNotIn((10, 6), knowledge[1].visible)
        hills['height'] = 2
        rules = decode_rule_catalog(root)
        update_visibility(world, [], [unit], rules, {}, knowledge)
        self.assertIn((10, 6), knowledge[1].visible)
        forest = terrain_at(world, 10, 8, 7)
        update_visibility(forest, [], [unit], rules, {}, knowledge)
        self.assertNotIn((10, 6), knowledge[1].visible)
        self.assertIn((10, 6), knowledge[1].known)

    def test_exploration_and_last_seen_improvements_survive_loss_of_sight(self) -> None:
        world = test_borders.world_map()
        knowledge = TileKnowledge()
        knowledge.observe(world, {(10, 10)})
        saved = knowledge.known_overlays[(10, 10)]
        changed = replace(world, tiles=tuple(replace(tile, overlays=Overlay(0)) for tile in world.tiles))
        knowledge.observe(changed, {(12, 10)})
        self.assertIn((10, 10), knowledge.known)
        self.assertNotIn((10, 10), knowledge.visible)
        self.assertEqual(knowledge.known_overlays[(10, 10)], saved)
        self.assertNotIn((10, 10), knowledge.frontier)
        knowledge.observe(changed, {(10, 10)})
        self.assertEqual(knowledge.known_overlays[(10, 10)], Overlay(0))

    def test_terrain_info_shows_active_upgrades_on_visible_and_remembered_tiles(self) -> None:
        game = GameState.from_scenario(test_game_state.GameStateTests().definition())
        point = (12, 10)
        overlays = Overlay.ROAD | Overlay.RAILROAD | Overlay.FORTRESS | Overlay.BARRICADE
        game.world = replace(game.world, tiles=tuple(
            replace(tile, overlays=overlays) if (tile.x, tile.y) == point else tile for tile in game.world.tiles))
        knowledge = game.visibility[game.human_player]
        knowledge.observe(game.world, {point})
        note = 'Improvements: Railroad, Barricade'
        self.assertIn(note, tile_information(game, *point).notes)

        game.world = replace(game.world, tiles=tuple(
            replace(tile, overlays=Overlay(0)) if (tile.x, tile.y) == point else tile for tile in game.world.tiles))
        knowledge.observe(game.world, {(10, 10)})
        fogged = tile_information(game, *point)
        self.assertIn('Outside current sight', fogged.notes)
        self.assertIn(note, fogged.notes)

    def test_radar_from_any_friendly_stacked_unit_but_not_enemy(self) -> None:
        definition = test_units.UnitInitializationTests().definition()
        rules = replace(definition.rules, units=(replace(definition.rules.units[0], abilities=UnitAbility(0)),
                                                replace(definition.rules.units[0], abilities=UnitAbility.RADAR)))
        world = test_borders.world_map()
        unit = Unit(0, 0, 1, 1, "Unit", 10, 10, 10, 10, 1, 3, 1.0)
        radar = replace(unit, id=1, prototype=1, owner=2)
        knowledge = {1: TileKnowledge(), 2: TileKnowledge()}
        update_visibility(world, [], [unit, radar], rules, {}, knowledge)
        self.assertEqual((len(knowledge[1].visible), len(knowledge[2].visible)), (9, 25))
        radar.owner = 1
        update_visibility(world, [], [unit, radar], rules, {}, knowledge)
        self.assertEqual((len(knowledge[1].visible), len(knowledge[2].visible)), (25, 0))
        self.assertEqual(len(knowledge[2].known), 25)

    def test_owned_territory_reveals_neighbors_and_map_edges_clip(self) -> None:
        definition = test_units.UnitInitializationTests().definition()
        world = test_borders.world_map()
        city = test_borders.city(1, 0, 0)
        knowledge = {1: TileKnowledge()}
        update_visibility(world, [city], [], definition.rules, {(0, 0): 1}, knowledge)
        self.assertEqual(knowledge[1].visible, {(0, 0), (1, 1), (2, 0), (0, 2)})
