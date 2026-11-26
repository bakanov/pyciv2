from dataclasses import replace
import unittest

from civ3_ai.production_ai import score_unit
from openciv3.unit_rules import UnitOrder, UnitDomain
from openciv3.diplomacy import Relationship
from openciv3.world import Overlay
import test_city_production


class UnitProductionAITests(unittest.TestCase):
    def fixture(self):
        game, city = test_city_production.CityProductionTests().fixture()
        unit = replace(game.scenario.rules.units[0], attack=2, defense=2, population_cost=0,
                       orders=UnitOrder(0), domain=UnitDomain.LAND)
        game.scenario.rules = replace(game.scenario.rules, units=(unit,))
        return game, city, unit

    def score(self, game, city, **changes):
        inputs = dict(best_attack=2, best_defense=2, open_city_spots=4, expanding=True,
                      unescorted_settler=False, worker_types=frozenset())
        inputs.update(changes)
        return score_unit(game, city, 0, 0, **inputs)

    def test_wartime_combat_weight(self):
        game, city, _ = self.fixture()
        peace = self.score(game, city)
        game.diplomacy.relationships[city.owner, 1] = Relationship(at_war=True)
        self.assertEqual(self.score(game, city) - peace, 10)

    def test_unprotected_city_rejects_defenseless_units(self):
        game, city, unit = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, units=(replace(unit, defense=0),))
        self.assertEqual(self.score(game, city), float('-inf'))

    def test_settlers_require_open_sites_and_worker_boost_uses_unimproved_tiles(self):
        game, city, unit = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, units=(replace(unit, orders=UnitOrder.BUILD_CITY, population_cost=1),))
        self.assertEqual(self.score(game, city, open_city_spots=0), float('-inf'))
        self.assertGreater(self.score(game, city, open_city_spots=4), self.score(game, city, open_city_spots=2))
        game.scenario.rules = replace(game.scenario.rules, units=(replace(unit, population_cost=1),))
        game.world = replace(game.world, tiles=tuple(replace(tile, overlays=Overlay(0)) for tile in game.world.tiles))
        game.scenario.world = game.world
        self.assertGreater(self.score(game, city, worker_types=frozenset({0})), self.score(game, city))

    def test_naval_policy_requires_ocean_and_reachable_frontier(self):
        game, city, unit = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, units=(replace(unit, domain=UnitDomain.SEA),))
        self.assertEqual(self.score(game, city), float('-inf'))
        center = game.world.tile_at(city.x, city.y)
        ocean = next(tile for tile in game.world.neighbors(center)
                     if all((other.x, other.y) != (tile.x, tile.y) for other in game.units))
        game.world = replace(game.world, tiles=tuple(
            replace(tile, base_terrain=11, overlay_terrain=11, freshwater=False) if tile is ocean else tile
            for tile in game.world.tiles))
        game.scenario.world = game.world
        knowledge = game.visibility[city.owner]
        knowledge.frontier.clear()
        self.assertEqual(self.score(game, city), float('-inf'))
        self.assertFalse(knowledge.fully_explored_oceans)
        knowledge.known.clear()
        knowledge.frontier.add((ocean.x, ocean.y))
        self.assertGreater(self.score(game, city), float('-inf'))
        self.assertEqual(knowledge.exploration_targets, {})
        game.diplomacy.relationships[city.owner, 1] = Relationship(at_war=True)
        self.assertEqual(self.score(game, city), float('-inf'))

    def test_zero_attack_maximum_is_finite(self):
        import math
        game, city, unit = self.fixture()
        game.scenario.rules = replace(game.scenario.rules, units=(replace(unit, attack=0),))
        self.assertTrue(math.isfinite(self.score(game, city, best_attack=0)))
