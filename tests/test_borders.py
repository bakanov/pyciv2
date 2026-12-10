from dataclasses import replace
import unittest

from openciv3.borders import expansion_level, natural_claims, resolve_claim
from openciv3.cities import City
from openciv3.world_grid import ring, tiles_with_rank, within_rank
from strategy.grid import tiles_with_rank as generic_tiles_with_rank
from strategy.grid_geometry import axis_delta, distance, rank_distance
import test_scenarios


def world_map():
    small = test_scenarios.WorldTests().make_world()
    tiles = tuple(replace(small.tiles[0], x=x, y=y, base_terrain=2)
                  for y in range(20) for x in range(y % 2, 20, 2))
    return replace(small, width=20, height=20, tiles=tiles, wrap_x=False)


def city(index, x, y, culture=0):
    return City(index, index, f"City {index}", x, y, False, False, 0, 0, False, None, culture={index: culture})


class GeometryTests(unittest.TestCase):
    def test_wrapping_distance_and_half_extent_ties(self) -> None:
        self.assertEqual(axis_delta(19, 1, 20, True), -2)
        self.assertEqual(axis_delta(1, 19, 20, True), 2)
        self.assertEqual(axis_delta(10, 0, 20, True), 10)
        self.assertEqual(axis_delta(0, 10, 20, True), -10)
        world = replace(world_map(), wrap_x=True)
        self.assertEqual(distance(world, world.tile_at(0, 10), world.tile_at(18, 10)), 1)
        self.assertEqual(rank_distance(world, world.tile_at(0, 10), world.tile_at(18, 10)), 1)

    def test_ring_order_and_big_fat_cross(self) -> None:
        world = world_map()
        center = world.tile_at(10, 10)
        self.assertEqual([(t.x, t.y) for t in ring(world, center, 1)],
                         [(10, 8), (11, 9), (12, 10), (11, 11), (10, 12), (9, 11), (8, 10), (9, 9)])
        self.assertEqual([(t.x, t.y) for t in ring(world, center, 1, clockwise=False)][:3], [(10, 8), (9, 9), (8, 10)])
        self.assertEqual(len(list(ring(world, center, 2))), 16)
        self.assertEqual(len(list(within_rank(world, center, 2))), 21)
        self.assertEqual(rank_distance(world, center, world.tile_at(10, 6)), 3)
        self.assertEqual(distance(world, center, world.tile_at(10, 6)), 2)

    def test_edges_small_wrapped_maps_and_invalid_radius(self) -> None:
        world = world_map()
        self.assertEqual(len(list(ring(world, world.tile_at(0, 0), 1))), 3)
        small = replace(test_scenarios.WorldTests().make_world(), wrap_y=True)
        tiles = list(within_rank(small, small.tiles[0], 3))
        self.assertEqual(len(tiles), len(set(tiles)))
        self.assertEqual(len(tiles), 4)
        with self.assertRaises(ValueError):
            list(ring(world, world.tiles[0], -1))

    def test_generic_and_game_traversal_agree_on_tiny_wrapped_map(self) -> None:
        world = replace(test_scenarios.WorldTests().make_world(), wrap_x=True, wrap_y=True)
        for center in world.tiles:
            for rank in (0, 1, 3, 5):
                with self.subTest(center=(center.x, center.y), rank=rank):
                    game_tiles = list(tiles_with_rank(world, center, rank))
                    self.assertEqual(game_tiles, list(generic_tiles_with_rank(world, center, rank)))
                    self.assertEqual(game_tiles[0], (center, 0))
                    self.assertEqual(len(game_tiles), len({(tile.x, tile.y) for tile, _ in game_tiles}))


class BorderTests(unittest.TestCase):
    def test_expansion_uses_current_owner_culture_and_exact_thresholds(self) -> None:
        for culture, level in ((0, 1), (9, 1), (10, 2), (99, 2), (100, 3), (10**20, 21)):
            self.assertEqual(expansion_level(city(1, 10, 10, culture)), level)
        captured = city(2, 10, 10, 0)
        captured.culture[1] = 10000
        self.assertEqual(expansion_level(captured), 1)

    def test_ocean_claims_capped_at_rank_two(self) -> None:
        world = world_map()
        world = replace(world, tiles=tuple(replace(tile, base_terrain=13) for tile in world.tiles))
        claims = list(natural_claims(world, city(1, 10, 10, 100), 13))
        self.assertEqual(len(claims), 21)
        self.assertEqual(len(list(natural_claims(world, city(1, 10, 10, 0), 13))), 9)

    def test_distance_then_projected_culture_then_north_counterclockwise(self) -> None:
        world = world_map()
        disputed = world.tile_at(10, 10)
        north, west = city(1, 10, 8), city(2, 8, 10)
        self.assertIs(resolve_claim(world, west, north, disputed, {1: 0, 2: 0}), north)
        self.assertIs(resolve_claim(world, north, west, disputed, {1: 0, 2: 1}), west)
        southwest = city(3, 9, 11)
        self.assertIs(resolve_claim(world, southwest, west, disputed, {2: 0, 3: 0}), west)
        far = city(4, 10, 6, 10000)
        self.assertIs(resolve_claim(world, far, north, disputed, {1: 0, 4: 100}), north)

    def test_claim_range_takes_precedence_for_gap_filling(self) -> None:
        world = world_map()
        disputed = world.tile_at(10, 10)
        near = city(1, 10, 6, 0)  # rank 3, outside expansion+1
        far = city(2, 10, 4, 1000)  # rank 4, within expansion+1
        self.assertIs(resolve_claim(world, near, far, disputed, {1: 0, 2: 0}), far)

    def test_village_starting_radius_is_a_floor_for_cultural_expansion(self) -> None:
        village = replace(city(1, 10, 10), is_village=True, border_level=2)
        for culture, level in ((0, 2), (10, 2), (99, 2), (100, 3)):
            village.culture[village.owner] = culture
            self.assertEqual(expansion_level(village), level)


class OwnershipTests(unittest.TestCase):
    def test_initial_claims_ignore_destroyed_cities_and_include_centers(self) -> None:
        from openciv3.borders import calculate_ownership
        from openciv3.cities import Resident
        world = world_map()
        first, destroyed = city(1, 10, 10), city(2, 4, 4)
        first.residents = [Resident(0, 1, 1)]
        owners = calculate_ownership(world, [first, destroyed], 13, {1: 0, 2: 0})
        self.assertEqual(len(owners), 9)
        self.assertEqual(owners[(10, 10)], 1)
        self.assertNotIn((4, 4), owners)

    def test_overlapping_claims_use_culture_and_do_not_cross_ocean_limit(self) -> None:
        from openciv3.borders import calculate_ownership
        from openciv3.cities import Resident
        world = world_map()
        first, second = city(1, 8, 10), city(2, 12, 10)
        for item in (first, second):
            item.residents = [Resident(0, item.owner, item.id)]
        owners = calculate_ownership(world, [first, second], 13, {1: 0, 2: 1})
        self.assertEqual(owners[(10, 10)], 2)
        self.assertEqual(owners[(8, 10)], 1)
        self.assertEqual(owners[(12, 10)], 2)
        world = replace(world, tiles=tuple(replace(tile, base_terrain=13) for tile in world.tiles))
        first.culture[1] = 1000
        owners = calculate_ownership(world, [first], 13, {1: 0})
        center = world.tile_at(first.x, first.y)
        self.assertTrue(all(rank_distance(world, center, world.tile_at(*point)) <= 2 for point in owners))

    def test_village_outer_ring_yields_to_a_closer_rival_claim(self) -> None:
        from openciv3.borders import calculate_ownership
        from openciv3.cities import Resident
        world = world_map()
        village = replace(city(1, 10, 10), is_village=True, border_level=2)
        rival = city(2, 14, 12)
        for item in (village, rival):
            item.residents = [Resident(0, item.owner, item.id)]
        owners = calculate_ownership(world, [village, rival], 13, {1: 0, 2: 0})
        self.assertEqual(owners[(9, 13)], village.id)
        self.assertEqual(owners[(12, 12)], rival.id)
        self.assertEqual(owners[(14, 12)], rival.id)

    def test_opposing_edges_fill_same_owner_gap_only(self) -> None:
        from openciv3.borders import calculate_ownership
        from openciv3.cities import Resident
        world = world_map()
        first, second = city(1, 8, 8), city(2, 12, 12)
        for item in (first, second):
            item.residents = [Resident(0, item.owner, item.id)]
        self.assertNotIn((10, 10), calculate_ownership(world, [first, second], 13, {1: 0, 2: 0}))
        second.owner = 1
        second.culture = {1: 0}
        self.assertIn((10, 10), calculate_ownership(world, [first, second], 13, {1: 0, 2: 0}))

    def test_new_gap_claims_can_close_a_second_gap(self) -> None:
        from openciv3.borders import calculate_ownership
        from openciv3.cities import Resident
        world = world_map()
        cities = [city(1, 5, 5), city(2, 9, 5), city(3, 7, 11)]
        for item in cities:
            item.owner = 1
            item.residents = [Resident(0, 1, item.id)]
        rates = dict.fromkeys((item.id for item in cities), 0)
        owners = calculate_ownership(world, cities, 13, rates)
        self.assertEqual(owners[(7, 7)], 1)
        self.assertEqual(owners, calculate_ownership(world, cities[::-1], 13, rates))
