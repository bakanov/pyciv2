from dataclasses import replace
from random import Random
import unittest

from openciv3.city_founding import can_found_city, found_city
from openciv3.city_lifecycle import destroy_city
from openciv3.city_production import create_city_unit
from openciv3.inflows import Inflow
from openciv3.rules import FoliageAction
from openciv3.unit_rules import UnitOrder
from openciv3.world import Overlay
import test_city_production
import test_pathfinding


class CityFoundingTests(unittest.TestCase):
    def fixture(self):
        game,old_city = test_city_production.CityProductionTests().fixture()
        game.scenario.rules = replace(game.scenario.rules,
            units=(replace(game.scenario.rules.units[0],orders=UnitOrder.BUILD_CITY),),
            global_rules=(replace(game.scenario.rules.global_rules[0],shields_cost_per_gold=8),),
            terrains=tuple(replace(t,allow_cities=True) for t in game.scenario.rules.terrains))
        settler = create_city_unit(game,old_city,0)
        game.cities.clear()
        game.ownership.clear()
        return game,settler

    def test_first_city_consumes_settler_and_assigns_citizen_and_production(self):
        game,settler = self.fixture()
        city = found_city(game,settler,'First',rng=Random(1))
        self.assertTrue(city.capital)
        self.assertEqual(city.size,1)
        self.assertEqual(city.residents[0].nationality,city.owner)
        self.assertNotIn(settler,game.units)
        self.assertEqual(game.ownership[(city.x,city.y)],city.id)
        # The fixture's only unit is a Settler, so the city falls back to Wealth.
        self.assertEqual((city.producing_unit, city.producing_building, city.producing_inflow),
                         (None, None, Inflow.WEALTH))
        game.validate()

    def test_adjacent_city_and_camp_reject_founding_without_consuming_unit(self):
        game,settler = self.fixture()
        city = found_city(game,settler,'First',rng=Random(1))
        second = create_city_unit(game,city,0)
        second.x,second.y = city.x+2,city.y
        self.assertFalse(can_found_city(game,second))
        with self.assertRaises(ValueError):
            found_city(game,second,'Invalid',rng=Random(1))
        second.x,second.y = 2,2
        test_pathfinding.PathfindingTests().change(game,(2,2),overlays=Overlay.BARBARIAN_CAMP)
        self.assertFalse(can_found_city(game,second))
        self.assertIn(second,game.units)

    def test_founding_clears_foliage_and_improvements_and_ruins(self):
        game,settler = self.fixture()
        rules = game.scenario.rules
        terrains = list(rules.terrains)
        terrains[4] = replace(terrains[4], worker_job=FoliageAction.CLEAR_FOREST)
        game.scenario.rules = replace(rules, terrains=tuple(terrains))
        test_pathfinding.PathfindingTests().change(game,(settler.x,settler.y),overlay_terrain=4,
            overlays=Overlay.MINE|Overlay.POLLUTION|Overlay.FORTRESS,ruin=1)
        city = found_city(game,settler,'Cleared',rng=Random(1))
        tile = game.world.tile_at(city.x,city.y)
        self.assertEqual(tile.overlay_terrain,tile.base_terrain)
        self.assertFalse(tile.overlays & (Overlay.MINE|Overlay.POLLUTION|Overlay.FORTRESS))
        self.assertEqual(tile.ruin,0)
        self.assertIs(game.scenario.world,game.world)
        game.validate()

    def test_founding_keeps_overlay_without_foliage_action(self):
        game, settler = self.fixture()
        rules = game.scenario.rules
        terrains = list(rules.terrains)
        terrains[7] = replace(terrains[7], worker_job=FoliageAction.NONE)
        game.scenario.rules = replace(rules, terrains=tuple(terrains))
        test_pathfinding.PathfindingTests().change(game, (settler.x, settler.y), overlay_terrain=7)
        city = found_city(game, settler, 'Kept', rng=Random(1))
        self.assertEqual(game.world.tile_at(city.x, city.y).overlay_terrain, 7)

    def test_second_city_preserves_capital_and_reassigns_center_worker(self):
        game,settler = self.fixture()
        first = found_city(game,settler,'First',rng=Random(1))
        first.disorder = True
        second = create_city_unit(game,first,0)
        second.x,second.y = 14,10
        new = found_city(game,second,'Second',rng=Random(1))
        self.assertFalse(new.capital)
        self.assertTrue(first.capital)
        self.assertTrue(first.disorder)
        self.assertNotEqual(first.id,new.id)
        self.assertTrue(all(r.tile_worked != (new.x,new.y) for c in game.cities for r in c.residents))
        game.validate()

    def test_destruction_clears_city_tile_and_leaves_ruins(self):
        game,settler = self.fixture()
        city = found_city(game,settler,'First',rng=Random(1))
        test_pathfinding.PathfindingTests().change(game,(city.x,city.y),overlays=Overlay.ROAD|Overlay.MINE)
        destroy_city(game,city)
        tile = game.world.tile_at(city.x,city.y)
        self.assertEqual(tile.overlays,Overlay(0))
        self.assertEqual(tile.ruin,1)
        self.assertEqual(tile.overlay_terrain,tile.base_terrain)
        game.validate()
