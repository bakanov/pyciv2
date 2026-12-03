"""Water-body classification and river crossings on the staggered map."""
from dataclasses import dataclass

from strategy.grid_geometry import axis_delta
from .world import Tile, WorldMap

Point = tuple[int, int]


def is_water(tile: Tile) -> bool:
    return tile.base_terrain in (11, 12, 13)


def land_strip(world: WorldMap, first: Tile, second: Tile) -> bool:
    if not is_water(first) or not is_water(second):
        return False
    dx = axis_delta(second.x, first.x, world.width, world.wrap_x)
    dy = axis_delta(second.y, first.y, world.height, world.wrap_y)
    sides: tuple[tuple[int, int], ...] = ()
    if dx == 0 and abs(dy) == 2:
        sides = ((-1, dy // 2), (1, dy // 2))
    elif dy == 0 and abs(dx) == 2:
        sides = ((dx // 2, -1), (dx // 2, 1))
    else:
        return False
    return all((tile := world.tile_at(first.x + x, first.y + y)) is not None and not is_water(tile)
               for x, y in sides)


def river_edges(world: WorldMap, tile: Tile) -> int:
    edges = tile.river_connections & 0xAA
    if world.biq_river_crossings:
        # BIQ stores cardinal crossings in the bonuses field, separate from the diagonal edges.
        north = (tile.bonuses >> 8) & 1
        east = (tile.bonuses >> 10) & 1
        south = (tile.bonuses >> 11) & 1
        west = (tile.bonuses >> 9) & 1
        return edges | north | (east << 2) | (south << 4) | (west << 6)
    # Cardinal corner crossings require a river edge on both sides of the path.
    checks = ((0, -2, 0, 7, 5, 1, 3), (2, 0, 2, 1, 7, 3, 5),
              (0, 2, 4, 5, 7, 3, 1), (-2, 0, 6, 7, 1, 5, 3))
    for dx, dy, bit, a, b, c, d in checks:
        neighbor = world.tile_at(tile.x + dx, tile.y + dy)
        if neighbor is not None and ((edges & (1 << a) or neighbor.river_connections & (1 << b))
                                     and (edges & (1 << c) or neighbor.river_connections & (1 << d))):
            edges |= 1 << bit
    return edges


def classify_freshwater(world: WorldMap) -> frozenset[Point]:
    remaining = {(tile.x, tile.y) for tile in world.tiles if is_water(tile)}
    fresh: set[Point] = set()
    while remaining:
        origin = remaining.pop()
        body = {origin}
        pending = [origin]
        while pending:
            point = pending.pop()
            tile = world.tile_at(*point)
            assert tile is not None
            for neighbor in world.neighbors(tile):
                other = (neighbor.x, neighbor.y)
                if other in remaining and not land_strip(world, tile, neighbor):
                    remaining.remove(other)
                    body.add(other)
                    pending.append(other)
        if len(body) <= 20:
            fresh.update(body)
    for tile in world.tiles:
        if not is_water(tile) or tile.freshwater is None:
            continue
        point = (tile.x, tile.y)
        if tile.freshwater:
            fresh.add(point)
        else:
            fresh.discard(point)
    return frozenset(fresh)


@dataclass(frozen=True)
class Hydrology:
    freshwater: frozenset[Point]

    @classmethod
    def from_world(cls, world: WorldMap) -> "Hydrology":
        return cls(world.freshwater_tiles)

    def fresh_access(self, world: WorldMap, tile: Tile) -> bool:
        return bool(river_edges(world, tile)) or any((n.x, n.y) in self.freshwater for n in world.neighbors(tile))

    def coastal(self, world: WorldMap, tile: Tile) -> bool:
        return any(is_water(n) and (n.x, n.y) not in self.freshwater for n in world.neighbors(tile))
