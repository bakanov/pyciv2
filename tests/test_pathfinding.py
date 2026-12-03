from dataclasses import replace
import unittest

from openciv3.pathfinding import find_goto_path, find_path, find_paths, movement_cost, UnitPath
from openciv3.unit_movement import MoveStatus, move_unit
from openciv3.rules import TechnologyEffect
from openciv3.unit_rules import UnitAbility, UnitDomain
from openciv3.world import Overlay
import test_unit_entry


class PathfindingTests(unittest.TestCase):
    def fixture(self):
        game, unit, _ = test_unit_entry.UnitEntryTests().fixture()
        game.world = replace(game.world, wrap_x=False, wrap_y=False, tiles=tuple(
            replace(t, base_terrain=0, overlay_terrain=0, overlays=Overlay(0), river_connections=0, continent=0)
            for t in game.world.tiles))
        game.scenario.rules = replace(game.scenario.rules, terrains=tuple(
            replace(t, movement_cost=1, impassable=False, impassable_by_wheeled=False)
            for t in game.scenario.rules.terrains))
        game.visibility[unit.owner].known = {(t.x,t.y) for t in game.world.tiles}
        game.visibility[unit.owner].visible = set(game.visibility[unit.owner].known)
        game.ownership.clear()
        return game, unit

    def change(self, game, point, **fields):
        game.world = replace(game.world, tiles=tuple(
            replace(t, **fields) if (t.x,t.y) == point else t for t in game.world.tiles))
        return game.world.tile_at(*point)

    def test_road_rail_and_unexplored_costs(self):
        game, unit = self.fixture()
        first = self.change(game, (10,10), overlays=Overlay.ROAD)
        second = self.change(game, (12,10), overlays=Overlay.ROAD)
        self.assertAlmostEqual(movement_cost(game, unit.owner, first, second), 1/3)
        first = self.change(game, (10,10), overlays=Overlay.RAILROAD)
        second = self.change(game, (12,10), overlays=Overlay.RAILROAD)
        self.assertEqual(movement_cost(game, unit.owner, first, second), 0)
        game.visibility[unit.owner].known.remove((12,10))
        self.assertEqual(movement_cost(game, unit.owner, first, second), 1)

    def test_route_preview_uses_remembered_roads_but_moves_charge_live_cost(self):
        game, unit = self.fixture()
        unit.x, unit.y = 10, 10
        unit.movement_remaining = 2
        source = self.change(game, (10, 10), overlays=Overlay.ROAD)
        point = (12, 10)
        target = self.change(game, point)
        knowledge = game.visibility[unit.owner]
        knowledge.visible.discard(point)
        knowledge.known_overlays[point] = Overlay.ROAD
        self.assertAlmostEqual(movement_cost(game, unit.owner, source, target), 1 / 3)
        self.assertEqual(move_unit(game, unit, target).status, MoveStatus.MOVED)
        self.assertEqual(unit.movement_remaining, 1)

    def test_terrain_cost_exemption_applies_to_route_and_movement(self):
        game, unit = self.fixture()
        unit.x, unit.y = 10, 10
        unit.movement_remaining = 2
        target = self.change(game, (12, 10), overlay_terrain=5)
        rules = game.scenario.rules
        terrains = list(rules.terrains)
        terrains[5] = replace(terrains[5], movement_cost=3)
        prototypes = list(rules.units)
        prototypes[unit.prototype] = replace(prototypes[unit.prototype], ignore_movement_cost=(5,))
        game.scenario.rules = replace(rules, terrains=tuple(terrains), units=tuple(prototypes))
        route = find_path(game, unit, target)
        self.assertEqual(route.steps, ((12, 10),))
        self.assertEqual(route.turns(game, unit), 1)
        self.assertEqual(move_unit(game, unit, target).status, MoveStatus.MOVED)
        self.assertEqual(unit.movement_remaining, 1)

    def test_all_terrain_as_roads_applies_to_preview_and_movement(self):
        game, unit = self.fixture()
        rules = game.scenario.rules
        kind = replace(rules.units[0], abilities=UnitAbility.ALL_TERRAIN_AS_ROADS, movement=1)
        game.scenario.rules = replace(rules, units=(kind,))
        unit.movement_remaining = 1
        source = game.world.tile_at(unit.x, unit.y)
        target = game.world.tile_at(12, 10)
        route = find_path(game, unit, target)
        self.assertAlmostEqual(route.cost, 1/3)
        result = move_unit(game, unit, target)
        self.assertEqual(result.status, MoveStatus.MOVED)
        self.assertAlmostEqual(result.cost, 1/3)
        self.assertAlmostEqual(unit.movement_remaining, 2/3)
        source = self.change(game, (source.x, source.y), overlays=Overlay.RAILROAD)
        target = self.change(game, (target.x, target.y), overlays=Overlay.RAILROAD)
        self.assertEqual(movement_cost(game, unit.owner, source, target, prototype=unit.prototype), 0)

    def test_river_requires_bridges(self):
        game, unit = self.fixture()
        first = self.change(game, (10,10), overlays=Overlay.ROAD, river_connections=1<<1)
        second = self.change(game, (11,9), overlays=Overlay.ROAD)
        game.players[unit.owner].known_technologies.clear()
        self.assertEqual(movement_cost(game, unit.owner, first, second), 1)
        tech = replace(game.scenario.rules.technologies[0], effects=TechnologyEffect.BRIDGES)
        game.scenario.rules = replace(game.scenario.rules, technologies=(tech,))
        game.players[unit.owner].known_technologies.add(0)
        self.assertAlmostEqual(movement_cost(game, unit.owner, first, second), 1/3)

    def test_foreign_roads_require_passage(self):
        game, unit = self.fixture()
        first = self.change(game, (10,10), overlays=Overlay.ROAD)
        second = self.change(game, (12,10), overlays=Overlay.ROAD)
        game.cities.append(replace(game.cities[0], id=1, owner=1, x=16))
        game.ownership[(12,10)] = 1
        self.assertEqual(movement_cost(game, unit.owner, first, second), 1)
        self.assertAlmostEqual(movement_cost(game, unit.owner, first, second, passage=frozenset({1})), 1/3)

    def test_zero_cost_detour_beats_direct_route(self):
        game, unit = self.fixture()
        rail = ((10,10),(11,9),(12,8),(13,9),(14,10))
        for point in rail:
            self.change(game, point, overlays=Overlay.RAILROAD)
        path = find_path(game, unit, game.world.tile_at(14,10))
        self.assertTrue(path.reachable)
        self.assertEqual(path.cost, 0)
        self.assertEqual(path.turns(game, unit), 0)
        self.assertNotIn((12,10), path.steps)
        self.assertEqual(path.steps[-1], (14,10))

    def test_adjacent_goto_crosses_river_directly_even_with_a_shorter_road_detour(self):
        game, unit = self.fixture()
        self.change(game, (10, 10), overlays=Overlay.ROAD, river_connections=1 << 1)
        self.change(game, (12, 10), overlays=Overlay.ROAD)
        target = self.change(game, (11, 9), overlays=Overlay.ROAD)
        game.players[unit.owner].known_technologies.clear()

        self.assertEqual(find_path(game, unit, target).steps, ((12, 10), (11, 9)))
        self.assertEqual(find_goto_path(game, unit, target).steps, ((11, 9),))

    def test_unreachable_and_same_tile_are_distinct(self):
        game, unit = self.fixture()
        current = game.world.tile_at(10,10)
        self.assertTrue(find_path(game, unit, current).reachable)
        for tile in game.world.neighbors(current):
            self.change(game, (tile.x,tile.y), base_terrain=11)
        path = find_path(game, unit, game.world.tile_at(14,10))
        self.assertFalse(path.reachable)
        self.assertEqual(path.turns(game, unit), -1)
        game.visibility[unit.owner].known.clear()
        self.assertTrue(find_path(game, unit, game.world.tile_at(14,10)).reachable)

    def test_road_turn_rounding_and_partial_movement(self):
        game, unit = self.fixture()
        points = ((10,10),(12,10),(14,10),(16,10),(18,10))
        for point in points:
            self.change(game, point, overlays=Overlay.ROAD)
        game.scenario.rules = replace(game.scenario.rules,
            units=(replace(game.scenario.rules.units[0], movement=1),))
        unit.movement_remaining = 1
        self.assertEqual(UnitPath(points[3], points[1:4], True).turns(game, unit), 1)
        path = UnitPath(points[4], points[1:], True)
        self.assertEqual(path.turns(game, unit), 2)
        self.assertEqual(path.estimate(game, unit), (2, (points[3], points[4])))
        unit.movement_remaining = 1/3
        self.assertEqual(path.turns(game, unit), 2)
        self.assertEqual(path.estimate(game, unit), (2, (points[1], points[4])))

    def test_foreign_destination_allowed_but_not_intermediate(self):
        game, unit = self.fixture()
        game.units.append(replace(unit, id=1, owner=1, x=12))
        target = game.world.tile_at(12,10)
        self.assertEqual(find_path(game, unit, target).steps, ((12,10),))
        self.assertNotIn((12,10), find_path(game, unit, game.world.tile_at(14,10)).steps)

    def test_ranked_paths_skip_unreachable_targets_and_do_not_cross_hostile_goals(self):
        game, unit = self.fixture()
        game.units.append(replace(unit, id=1, owner=1, x=12))
        unreachable = self.change(game, (10, 8), base_terrain=11)
        hostile = game.world.tile_at(12, 10)
        farther = game.world.tile_at(14, 10)
        blocked_path, attack_path, detour = find_paths(game, unit, (unreachable, hostile, farther))
        self.assertFalse(blocked_path.reachable)
        self.assertEqual(attack_path.steps, ((12, 10),))
        self.assertTrue(detour.reachable)
        self.assertNotIn((12, 10), detour.steps)

    def test_naval_land_strip_requires_detour(self):
        game, unit = self.fixture()
        game.scenario.rules = replace(game.scenario.rules,
            units=(replace(game.scenario.rules.units[0], domain=UnitDomain.SEA),))
        for point in ((10,10),(12,10),(9,9),(10,8),(11,7),(12,8),(13,9)):
            self.change(game, point, base_terrain=11)
        path = find_path(game, unit, game.world.tile_at(12,10))
        self.assertTrue(path.reachable)
        self.assertGreater(len(path.steps), 1)
        self.assertEqual(find_goto_path(game, unit, game.world.tile_at(12,10)), path)

        game.players[unit.owner].human = True
        game.visibility[unit.owner].known.remove((10, 8))
        destinations = [(12, 10), (10, 8), (13, 9), (12, 10)]
        targets = [game.world.tile_at(*point) for point in destinations]
        paths = list(find_paths(game, unit, targets))
        self.assertEqual([result.destination for result in paths], destinations)
        self.assertTrue(all(result.reachable for result in paths))
