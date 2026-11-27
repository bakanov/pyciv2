import hashlib
import json
import struct
from dataclasses import replace

from py4godot.classes import gdclass
from py4godot.classes.Node import Node
from strategy.height_map import HeightMap
from strategy.noise import OpenSimplexNoise
from openciv3.runtime import services
from openciv3.world_shape import COAST, OCEAN, Landform, generate_shape
from openciv3.world_size import WorldSize
from openciv3.hydrology import is_water
from strategy.random import MapRandom
from openciv3.world import Overlay, Tile, WorldMap
from openciv3.world_elevation import WorldAge, add_elevation
from openciv3.world_vegetation import Climate, FOREST, JUNGLE, add_vegetation
from openciv3.world_biomes import Temperature, assign_biomes, split_regions
from openciv3.world_rivers import add_flood_plains, add_rivers
from openciv3.world_resources import add_resources
from openciv3.world_starts import choose_starts
from openciv3.world_extras import add_barbarian_camps, add_bonus_grassland
from openciv3.binary import Record
from openciv3.rules import Resource, ResourceKind, Terrain, Yield


@gdclass
class HeightMapSmoke(Node):
    def run(self) -> bool:
        path = services().project.parent / 'tests/fixtures/legacy_noise.json'
        reference = json.loads(path.read_text())
        generators = {row['seed']: OpenSimplexNoise(row['seed']) for row in reference['samples']}
        for row in reference['samples']:
            assert generators[row['seed']].evaluate(list(row['point'])) == row['value']
        for row in reference['heights']:
            height = HeightMap(row['seed'], row['width'], row['height'], row['scale'],
                               wrap_x=row['wx'], wrap_y=row['wy'], force_low_poles=row['force'])
            pixels = bytes(height.get_height(x, y) for x in range(height.width) for y in range(height.height))
            assert hashlib.sha256(pixels).hexdigest() == row['sha']
            assert [height.find_sea_level(p) for p in (0, 60, 70, 80, 100)] == row['sea']
        size = WorldSize(16, 100, 'Smoke', 40, 4, 4, 40)
        for form in Landform:
            world = generate_shape(size, 42, form, 70, max_attempts=1).world
            assert len(world.tiles) == 800
            assert any(not is_water(tile) for tile in world.tiles)
            for tile in world.tiles:
                assert tile.continent >= 0
                if not is_water(tile):
                    assert all(not is_water(n) or n.base_terrain == COAST for n in world.neighbors(tile))
                if tile.base_terrain == COAST:
                    assert not any(n.base_terrain == OCEAN for n in world.neighbors(tile))
        elevation = json.loads((path.parent / 'legacy_elevation.json').read_text())
        for row in elevation['randoms']:
            random = MapRandom(row['seed'])
            assert [random.next() for _ in range(30)] == row['raw']
            assert [random.next(100) for _ in range(30)] == row['bounded']
            assert [random.next_double() for _ in range(30)] == row['doubles']
            assert [random.next_range(-2147483648, 2147483647) for _ in range(30)] == row['large']
        for row in elevation['elevations']:
            tiles: list[Tile] = []
            for y in range(60):
                for x in range(y % 2, 80, 2):
                    terrain = 13 if (x + 3 * y) % 7 == 0 else 2
                    tiles.append(Tile(x, y, -1, -1, -1, terrain, terrain, 0, 0, Overlay(0), 0, 0,
                                      -1, -1, -1, False, 0, -1))
            world = WorldMap(80, 60, True, False, False, row['seed'], 4, 4, (), tuple(tiles), (), (), ())
            result = add_elevation(world, WorldAge(row['age']))
            assert hashlib.sha256(bytes(t.overlay_terrain for t in result.tiles)).hexdigest() == row['sha']
        for climate in Climate:
            planted = add_vegetation(result, climate)
            assert any(t.overlay_terrain == FOREST for t in planted.tiles)
            assert any(t.overlay_terrain == JUNGLE for t in planted.tiles)
            for before, after in zip(result.tiles, planted.tiles):
                assert before.base_terrain == after.base_terrain
                if is_water(before) or before.overlay_terrain in (5, 6, 10):
                    assert before == after
        biomes = json.loads((path.parent / 'legacy_biomes.json').read_text())
        for row in (biomes[0], biomes[-1]):
            tiles = []
            for y in range(60):
                for x in range(y % 2, 80, 2):
                    terrain = 13 if (x + 3 * y) % 7 == 0 else 2
                    overlay = (13 if terrain == 13 else 5 if (x + 5 * y) % 11 == 0
                               else 6 if (x + 7 * y) % 13 == 0 else 10 if (x + 9 * y) % 23 == 0 else 2)
                    tiles.append(Tile(x, y, -1, -1, -1, terrain, overlay, 0, 0, Overlay(0), 0, 0,
                                      -1, -1, -1, False, 0, -1))
            world = replace(world, seed=row['seed'], tiles=tuple(tiles))
            regions = split_regions(world)
            assert hashlib.sha256(struct.pack('<' + 'i' * len(regions), *regions)).hexdigest() == row['regions_sha']
            result = assign_biomes(world, regions, Temperature(row['temperature']), Climate(row['climate']))
            assert hashlib.sha256(bytes(v for t in result.tiles for v in
                                        (t.base_terrain, t.overlay_terrain))).hexdigest() == row['sha']
        rivers = json.loads((path.parent / 'legacy_rivers.json').read_text())
        for row in (rivers[0], rivers[-1]):
            tiles = []
            for y in range(60):
                for x in range(y % 2, 80, 2):
                    terrain = 13 if x < 8 or x > 72 else 0 if (x + 3 * y) % 9 == 0 else 2
                    overlay = 13 if terrain == 13 else 5 if (x + 5 * y) % 17 == 0 else terrain
                    tiles.append(Tile(x, y, -1, -1, -1, terrain, overlay, 0, 0, Overlay(0), 0, 0,
                                      -1, -1, -1, False, 0, -1))
            world = replace(world, seed=row['seed'], wrap_y=True, tiles=tuple(tiles))
            result = add_flood_plains(add_rivers(world, row['ocean']))
            assert hashlib.sha256(bytes(v for t in result.tiles for v in
                                        (t.river_connections, t.base_terrain, t.overlay_terrain))).hexdigest() == row['sha']
        resource_vectors = json.loads((path.parent / 'legacy_resources.json').read_text())
        resources = tuple(Resource(f'r{i}', '', ResourceKind(kind), ratio, 0, i, -1, Yield(0, 0, 0))
                          for i, (kind, ratio) in enumerate(zip((1, 1, 2, 2, 0, 0, 0), (0, 100, 150, 0, 0, 0, 0))))
        allowed = ((), (0, 2, 4), (0, 2, 4), (), (), (), (2,), (0, 1), (), (), (), (3, 5), (), ())
        base = Terrain.from_record(Record(memoryview(bytes(233)), 'TERR'))
        terrains = tuple(replace(base, possible_resources=permissions) for permissions in allowed)
        for row in (resource_vectors[0], resource_vectors[-1]):
            tiles = []
            for y in range(60):
                for x in range(y % 2, 80, 2):
                    continent = 0 if x < 32 else 1 if x < 48 else 2
                    terrain = (2, 11, 1)[continent]
                    overlay = (11 if continent == 1 else 7 if (x + 3 * y) % 7 == 0
                               else 6 if (x + 5 * y) % 11 == 0 else terrain)
                    tiles.append(Tile(x, y, -1, -1, -1, terrain, overlay, continent, 0, Overlay(0), 0, 0,
                                      -1, -1, -1, False, 0, -1))
            world = replace(world, seed=row['seed'], civilization_count=row['civs'], tiles=tuple(tiles))
            result = add_resources(world, resources, terrains)
            ids = [t.resource for t in result.tiles]
            assert hashlib.sha256(struct.pack('<' + 'i' * len(ids), *ids)).hexdigest() == row['sha']
        terrains = tuple(replace(t, allow_cities=i < 11 and i not in (6, 10), yields=Yield(2, 1, 0))
                         for i, t in enumerate(terrains))
        result = add_bonus_grassland(result)
        starts = choose_starts(result, resources, terrains, lambda tile: terrains[tile.overlay_terrain].yields)
        assert starts.complete
        assert len(set(starts.points)) == result.civilization_count
        result = add_barbarian_camps(result, resources, 3, starts.points)
        assert any(t.bonus_grassland for t in result.tiles)
        assert any(t.overlays & Overlay.BARBARIAN_CAMP for t in result.tiles)
        return True
