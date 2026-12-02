"""Geometry for wrapped, staggered grids with eight neighboring directions."""
from collections.abc import Iterator
from functools import lru_cache
from typing import Protocol, TypeVar


class GridPoint(Protocol):
    @property
    def x(self) -> int: ...

    @property
    def y(self) -> int: ...


class DistanceMap(Protocol):
    @property
    def width(self) -> int: ...

    @property
    def height(self) -> int: ...

    @property
    def wrap_x(self) -> bool: ...

    @property
    def wrap_y(self) -> bool: ...


MapPoint = TypeVar("MapPoint", bound=GridPoint, covariant=True)
Point = TypeVar("Point", bound=GridPoint)


class GridMap(Protocol[MapPoint]):
    @property
    def width(self) -> int: ...

    @property
    def height(self) -> int: ...

    @property
    def wrap_x(self) -> bool: ...

    @property
    def wrap_y(self) -> bool: ...

    def tile_at(self, x: int, y: int) -> MapPoint | None: ...


def axis_delta(first: int, second: int, extent: int, wrap: bool) -> int:
    delta = first - second
    if wrap:
        if delta > extent // 2:
            delta -= extent
        elif delta < -(extent // 2):
            delta += extent
    return delta


def distance(world: DistanceMap, first: GridPoint, second: GridPoint) -> int:
    dx = abs(axis_delta(first.x, second.x, world.width, world.wrap_x))
    dy = abs(axis_delta(first.y, second.y, world.height, world.wrap_y))
    return (dx + dy) // 2


def rank_distance(world: DistanceMap, first: GridPoint, second: GridPoint) -> int:
    dx = abs(axis_delta(first.x, second.x, world.width, world.wrap_x))
    dy = abs(axis_delta(first.y, second.y, world.height, world.wrap_y))
    return (dx + dy) // 2 + abs(dx - dy) // 4


def _ring_offsets(radius: int, clockwise: bool) -> Iterator[tuple[int, int]]:
    x, y = 0, -2 * radius
    directions = ((1, 1), (-1, 1), (-1, -1), (1, -1)) if clockwise else ((-1, 1), (1, 1), (1, -1), (-1, -1))
    for dx, dy in directions:
        for _ in range(2 * radius):
            yield x, y
            x, y = x + dx, y + dy


def ring(world: GridMap[Point], center: Point, radius: int, *, clockwise: bool = True) -> Iterator[Point]:
    """Visit from north, including square corners; skip off-map positions."""
    if radius < 0:
        raise ValueError("Ring radius must be nonnegative")
    if radius == 0:
        yield center
        return
    for dx, dy in _ring_offsets(radius, clockwise):
        tile = world.tile_at(center.x + dx, center.y + dy)
        if tile is not None:
            yield tile


@lru_cache(maxsize=32)
def _rank_offsets(rank: int) -> tuple[tuple[int, int, int], ...]:
    offsets: list[tuple[int, int, int]] = []
    for radius in range(1, rank + 1):
        for dx, dy in _ring_offsets(radius, clockwise=True):
            distance = (abs(dx) + abs(dy)) // 2 + abs(abs(dx) - abs(dy)) // 4
            if distance <= rank:
                offsets.append((dx, dy, distance))
    return tuple(offsets)


def within_rank(world: GridMap[Point], center: Point, rank: int) -> Iterator[Point]:
    for tile, _ in tiles_with_rank(world, center, rank):
        yield tile


def tiles_with_rank(world: GridMap[Point], center: Point, rank: int) -> Iterator[tuple[Point, int]]:
    """Spiral order, with duplicate wrapped tiles removed on small maps."""
    if rank < 0:
        raise ValueError("Border rank must be nonnegative")
    # Offsets are already the shortest wrapped distances when the rings fit
    # within half of each wrapped axis. Each offset then identifies a unique tile.
    if (not world.wrap_x or world.width > 4 * rank) and (not world.wrap_y or world.height > 4 * rank):
        yield center, 0
        for dx, dy, tile_rank in _rank_offsets(rank):
            if (tile := world.tile_at(center.x + dx, center.y + dy)) is not None:
                yield tile, tile_rank
        return
    seen: set[tuple[int, int]] = set()
    for radius in range(rank + 1):
        for tile in ring(world, center, radius):
            point = (tile.x, tile.y)
            if point not in seen and (tile_rank := rank_distance(world, center, tile)) <= rank:
                seen.add(point)
                yield tile, tile_rank
