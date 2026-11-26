from dataclasses import replace
import unittest

from openciv3.hydrology import Hydrology, is_water
from openciv3.world_shape import (COAST, SEA, OCEAN, GRASSLAND, Landform,
                                 acceptable, continental_shelf, generate_shape,
                                 label_continents, landmass_sizes)
from openciv3.world_size import WorldSize
import test_borders


class WorldShapeTests(unittest.TestCase):
    def world(self, land, *, wrap=False):
        base = test_borders.world_map()
        return replace(base, wrap_x=wrap, civilization_count=4, tiles=tuple(replace(tile,
            base_terrain=GRASSLAND if (tile.x,tile.y) in land else OCEAN,
            overlay_terrain=GRASSLAND if (tile.x,tile.y) in land else OCEAN)
            for tile in base.tiles))

    def test_land_and_water_components_connect_across_wrapped_seam(self):
        land = {(0,10),(18,10)}
        closed = label_continents(self.world(land))
        wrapped = label_continents(self.world(land,wrap=True))
        self.assertEqual(landmass_sizes(closed),(1,1))
        self.assertEqual(landmass_sizes(wrapped),(2,))
        self.assertEqual(wrapped.tile_at(0,10).continent,wrapped.tile_at(18,10).continent)
        self.assertNotEqual(wrapped.tile_at(0,10).continent,wrapped.tile_at(2,10).continent)

    def test_land_barrier_separates_corner_touching_water_bodies(self):
        base = test_borders.world_map()
        water = {(8,10),(10,10)}
        land = {(tile.x,tile.y) for tile in base.tiles}-water
        split = label_continents(self.world(land))
        self.assertNotEqual(split.tile_at(8,10).continent,split.tile_at(10,10).continent)
        joined = label_continents(self.world(land-{(9,9)}))
        self.assertEqual(joined.tile_at(8,10).continent,joined.tile_at(10,10).continent)
        self.assertEqual(len(Hydrology.from_world(joined).freshwater),3)

    def test_shelf_is_two_rings_and_keeps_continents_and_land_unchanged(self):
        world = label_continents(self.world({(0,10)},wrap=True))
        shelf = continental_shelf(world)
        self.assertEqual(shelf.tile_at(0,10).base_terrain,GRASSLAND)
        self.assertEqual(shelf.tile_at(18,10).base_terrain,COAST)
        self.assertEqual(shelf.tile_at(16,10).base_terrain,SEA)
        self.assertEqual(shelf.tile_at(14,10).base_terrain,OCEAN)
        self.assertEqual([t.continent for t in shelf.tiles],[t.continent for t in world.tiles])
        for tile in shelf.tiles:
            self.assertEqual(tile.base_terrain,tile.overlay_terrain)
            if not is_water(tile):
                self.assertTrue(all(n.base_terrain in (GRASSLAND,COAST) for n in shelf.neighbors(tile)))
            if tile.base_terrain == COAST:
                self.assertFalse(any(n.base_terrain == OCEAN for n in shelf.neighbors(tile)))

    def test_acceptance_rejects_empty_and_polar_land_and_requires_multiple_continents(self):
        empty = label_continents(self.world(set()))
        for form in Landform:
            self.assertFalse(acceptable(empty,form,70))
        scattered = label_continents(self.world({(2,8),(10,8),(16,12)}))
        self.assertTrue(acceptable(scattered,Landform.CONTINENTS,70))
        self.assertFalse(acceptable(scattered,Landform.PANGAEA,70))
        self.assertFalse(acceptable(scattered,Landform.ARCHIPELAGO,70))
        central = {(tile.x,tile.y) for tile in empty.tiles if 6 <= tile.y <= 15 and 4 <= tile.x <= 15}
        self.assertTrue(acceptable(label_continents(self.world(central)),Landform.PANGAEA,70))
        polar = {(tile.x,tile.y) for tile in empty.tiles if tile.y <= 6}
        self.assertFalse(acceptable(label_continents(self.world(polar)),Landform.PANGAEA,70))

    def test_shape_only_generation_allows_zero_civilizations(self):
        size = WorldSize(0, 0, 'Terrain preview', 20, 0, 0, 20)
        shape = generate_shape(size, 42, Landform.PANGAEA, 70, max_attempts=1)
        self.assertEqual(shape.world.civilization_count, 0)
        self.assertEqual(len(shape.world.tiles), 200)

    def test_generation_normalizes_dimensions_and_reports_bounded_fallback(self):
        size = WorldSize(16,100,'Test',21,4,8,21)
        first = generate_shape(size,42,Landform.ARCHIPELAGO,70,max_attempts=1)
        second = generate_shape(size,42,Landform.ARCHIPELAGO,70,max_attempts=1)
        self.assertEqual(first,second)
        self.assertEqual((first.world.width,first.world.height,len(first.world.tiles)),(20,20,200))
        self.assertEqual((size.width,size.height),(21,21))
        self.assertFalse(first.accepted)  # Fewer than 8 * 81 land tiles can exist.
        self.assertEqual(first.attempts,1)
        self.assertEqual(first.world.seed,42)
        self.assertTrue(first.world.wrap_x)
        self.assertFalse(first.world.wrap_y)
        self.assertTrue(all(tile.x % 2 == tile.y % 2 for tile in first.world.tiles))
        self.assertTrue(all(tile.resource == -1 and tile.continent >= 0 for tile in first.world.tiles))
        retried = generate_shape(size,42,Landform.ARCHIPELAGO,70,max_attempts=2)
        self.assertEqual(retried.attempts,2)
        self.assertNotEqual(retried.world.tiles,first.world.tiles)

    def test_invalid_parameters_fail_before_generating(self):
        size = WorldSize(16,100,'Test',20,4,4,20)
        for bad_size,coverage,attempts in ((replace(size,width=1),70,1),
                                          (replace(size,civilization_count=-1),70,1),
                                          (size,65,1),(size,70,0)):
            with self.assertRaises(ValueError):
                generate_shape(bad_size,1,Landform.CONTINENTS,coverage,max_attempts=attempts)

    def test_full_retry_pipeline_finds_each_landform(self):
        size = WorldSize(16,100,'Test',100,4,4,100)
        for form in Landform:
            with self.subTest(landform=form):
                result = generate_shape(size,0,form,70)
                self.assertTrue(result.accepted)
                self.assertTrue(acceptable(result.world,form,70))
                self.assertLessEqual(result.attempts,30)
                self.assertEqual(len(result.world.tiles),5000)
