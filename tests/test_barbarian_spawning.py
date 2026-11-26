from dataclasses import replace
from random import Random
import unittest

from openciv3.barbarian_spawning import spawn_barbarians, select_barbarian_type, select_spawn_tile
from openciv3.city_production import create_city_unit
from openciv3.hydrology import Hydrology
from openciv3.unit_rules import UnitDomain
from openciv3.world import Overlay
from openciv3.turn_phases import advance_economic_round
import test_turn_phases


class Draws(Random):
    def __init__(self, values):
        super().__init__(0)
        self.values = iter(values)

    def randrange(self, *args):
        return next(self.values)

    def shuffle(self, sequence):
        pass


class BarbarianSpawningTests(unittest.TestCase):
    def fixture(self):
        game, city = test_turn_phases.TurnPhaseTests().fixture()
        source = game.scenario.rules.units[0]
        game.scenario.rules = replace(game.scenario.rules,
            units=(source, replace(source, name='Advanced'), replace(source, domain=UnitDomain.SEA)),
            global_rules=(replace(game.scenario.rules.global_rules[0],
                basic_barbarian_unit_type=0, advanced_barbarian_unit_type=1, barbarian_sea_unit_type=2),))
        game.world = replace(game.world, tiles=tuple(replace(tile, base_terrain=0, overlay_terrain=0,
            overlays=int(Overlay.BARBARIAN_CAMP) if (tile.x,tile.y) in ((4,4),(8,4)) else 0)
            for tile in game.world.tiles))
        game.scenario.world = game.world
        return game

    def test_sampled_camps_create_base_hp_units_with_unique_ids(self):
        game = self.fixture()
        units = spawn_barbarians(game, rng=Draws([1, 24]))
        self.assertEqual(len(units), 1)
        unit = units[0]
        self.assertEqual((unit.prototype, unit.owner, unit.experience, unit.hit_points), (1,0,0,2))
        self.assertEqual((unit.x, unit.y), (4,4))
        self.assertEqual(len({u.id for u in game.units}), len(game.units))

    def test_disabled_empty_and_single_camp_do_not_spawn(self):
        game = self.fixture()
        game.barbarian_activity = -1
        self.assertEqual(spawn_barbarians(game, rng=Draws([])), ())
        game.barbarian_activity = 1
        game.world = replace(game.world, tiles=tuple(replace(t, overlays=0) for t in game.world.tiles))
        self.assertEqual(spawn_barbarians(game, rng=Draws([])), ())
        game.world = replace(game.world, tiles=tuple(replace(t, overlays=128 if (t.x,t.y)==(4,4) else 0) for t in game.world.tiles))
        self.assertEqual(spawn_barbarians(game, rng=Draws([0])), ())

    def test_coastal_selection_and_probability_boundaries(self):
        game = self.fixture()
        game.world = replace(game.world, tiles=tuple(replace(t, base_terrain=11) if (t.x,t.y)==(4,2) else t for t in game.world.tiles))
        camp = game.world.tile_at(4,4)
        self.assertEqual(select_barbarian_type(game, camp, Draws([19])), 2)
        self.assertEqual(select_barbarian_type(game, camp, Draws([20,24])), 1)
        self.assertEqual(select_barbarian_type(game, camp, Draws([20,25])), 0)
        # A coastal lake can select a ship but cannot receive it.
        self.assertEqual(spawn_barbarians(game, rng=Draws([1,19])), ())

    def test_sea_placement_avoids_lakes_and_foreign_units_uses_second_ring(self):
        game = self.fixture()
        create_city_unit(game, game.cities[0], 0)
        water = {(4,2),(4,0)}
        game.world = replace(game.world, tiles=tuple(replace(t, base_terrain=11) if (t.x,t.y) in water else t for t in game.world.tiles))
        camp = game.world.tile_at(4,4)
        self.assertIsNone(select_spawn_tile(game, camp, 2, Hydrology(frozenset(water))))
        tile = select_spawn_tile(game, camp, 2, Hydrology(frozenset({(4,2)})))
        self.assertEqual((tile.x,tile.y), (4,0))
        game.units[0].x, game.units[0].y = 4,2
        tile = select_spawn_tile(game, camp, 2, Hydrology(frozenset()))
        self.assertEqual((tile.x,tile.y), (4,0))
        game.units[0].owner = 0
        tile = select_spawn_tile(game, camp, 2, Hydrology(frozenset()))
        self.assertEqual((tile.x,tile.y), (4,2))

    def test_round_includes_spawned_barbarians_and_resets_them(self):
        game = self.fixture()
        test_turn_phases.TurnPhaseTests().end_all(game)
        reports = advance_economic_round(game, rng=Draws([1,25]))
        report = next(r for r in reports if r.owner == 0)
        self.assertEqual(len(report.units_created), 1)
        unit = next(u for u in game.units if u.id == report.units_created[0])
        self.assertEqual(unit.defensive_bombards_remaining, 1)
