"""Seeded river growth and desert flood plains on staggered generated maps."""
from dataclasses import dataclass, field, replace

from strategy.height_map import HeightMap
from .hydrology import is_water, river_edges
from strategy.random import MapRandom, seed32
from .world import Tile, WorldMap, shuffled_tiles
from .world_elevation import HILLS, MOUNTAINS, VOLCANO

_OFFSETS = ((0, -2), (1, -1), (2, 0), (1, 1), (0, 2), (-1, 1), (-2, 0), (-1, -1))
_INVALID = -2147483648


def _default_random() -> MapRandom:
    return MapRandom(0)


def _default_heights() -> HeightMap:
    return HeightMap(0, 2, 2, .1)


@dataclass
class _RiverGrowth:
    world: WorldMap
    random: MapRandom = field(default_factory=_default_random)
    heights: HeightMap = field(default_factory=_default_heights)
    flags: list[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.random = MapRandom(seed32(self.world.seed + 0xabc12))
        self.heights = HeightMap(seed32(self.world.seed + 0x21cba), self.world.width, self.world.height, .1)
        self.flags = [tile.river_connections for tile in self.world.tiles]

    def index(self, tile: Tile) -> int:
        return tile.y * (self.world.width // 2) + tile.x // 2

    def neighbor(self, tile: Tile, direction: int) -> Tile | None:
        dx, dy = _OFFSETS[direction]
        return self.world.tile_at(tile.x + dx, tile.y + dy)

    def borders(self, tile: Tile | None) -> bool:
        return tile is not None and bool(self.flags[self.index(tile)])

    def edge(self, tile: Tile, direction: int) -> list[int]:
        self.flags[self.index(tile)] |= 1 << direction
        neighbor = self.neighbor(tile, direction)
        if neighbor is not None:
            self.flags[self.index(neighbor)] |= 1 << ((direction + 4) % 8)
        return self.flags

    def mark(self, tile: Tile, incoming: int) -> list[int]:
        if incoming in (1, 5):
            self.flags = self.edge(tile, 3)
        else:
            self.flags = self.edge(tile, 5)
        if incoming == 7:
            neighbor = self.neighbor(tile, 3)
            if neighbor is not None and self.flags[self.index(neighbor)] & (1 << 3):
                self.flags = self.edge(neighbor, 5)
        elif incoming == 1:
            neighbor = self.neighbor(tile, 5)
            if neighbor is not None and self.flags[self.index(neighbor)] & (1 << 5):
                self.flags = self.edge(neighbor, 3)
        return self.flags

    def score(self, tile: Tile, direction: int) -> int:
        neighbor = self.neighbor(tile, direction)
        if neighbor is None or self.borders(neighbor):
            return _INVALID
        onward = [self.neighbor(neighbor, d) for d in ((direction + 6) % 8, (direction + 2) % 8, direction)]
        if any(self.borders(other) for other in onward):
            return _INVALID
        if is_water(neighbor):
            return 1000
        if any(other is not None and is_water(other) for other in onward):
            return 500
        # Preserve the original arithmetic, even though its comment described
        # descent: the legacy generator prefers larger neighbor-minus-current.
        return self.heights.get_height(neighbor.x, neighbor.y) - self.heights.get_height(tile.x, tile.y)

    def flow(self, tile: Tile | None, incoming: int, depth: int = 0) -> '_RiverGrowth':
        if depth > 16 or tile is None or is_water(tile):
            return self
        self.flags = self.mark(tile, incoming)
        directions = ((incoming + 6) % 8, (incoming + 2) % 8, incoming)
        scores = [self.score(tile, direction) for direction in directions]
        best = max(range(3), key=lambda index: scores[index])
        if scores[best] == _INVALID:
            return self
        self = self.flow(self.neighbor(tile, directions[best]), directions[best], depth + 1)
        second = max((index for index in range(3) if index != best), key=lambda index: scores[index])
        if scores[second] != _INVALID and scores[best] < scores[second] + 30 and self.random.next(100) < 33:
            self = self.flow(self.neighbor(tile, directions[second]), directions[second], depth + 1)
        return self

    def generate(self, ocean_percent: int) -> WorldMap:
        sources = [tile for tile in self.world.tiles if tile.overlay_terrain in (HILLS, MOUNTAINS, VOLCANO)
                   and all(not is_water(n) for n in self.world.neighbors(tile))]
        random = self.random
        sources = shuffled_tiles(random, sources)
        self.random = random
        expected_land = int(len(self.world.tiles) * (1 - ocean_percent / 100.0))
        maximum = int(expected_land / 100.0)
        started = 0
        for tile in sources:
            if started == maximum:
                break
            if self.borders(tile):
                continue
            directions = (1, 7, 5, 3)
            scores = [self.score(tile, direction) for direction in directions]
            best = max(range(4), key=lambda index: scores[index])
            if scores[best] != _INVALID:
                started += 1
                self = self.flow(tile, directions[best])
        world = replace(self.world, tiles=tuple(replace(t, river_connections=flags)
                                               for t, flags in zip(self.world.tiles, self.flags)))
        return replace(world, tiles=tuple(replace(t, river_connections=river_edges(world, t)) for t in world.tiles))


def add_rivers(world: WorldMap, ocean_percent: int) -> WorldMap:
    if ocean_percent not in (60, 70, 80):
        raise ValueError('Ocean coverage must be 60, 70 or 80 percent')
    return _RiverGrowth(world).generate(ocean_percent)


def add_flood_plains(world: WorldMap) -> WorldMap:
    return replace(world, tiles=tuple(
        replace(tile, base_terrain=4, overlay_terrain=4)
        if tile.base_terrain == 0 and tile.overlay_terrain == 0 and river_edges(world, tile)
        else tile for tile in world.tiles))
