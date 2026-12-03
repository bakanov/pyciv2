"""Tile traversal for maps implementing the staggered grid contract."""
from collections.abc import Iterator
from typing import Protocol, TypeVar

from .grid_geometry import DistanceMap as DistanceMap, GridPoint as GridPoint
from .grid_geometry import axis_delta as axis_delta, distance as distance, rank_distance as rank_distance
from .grid_geometry import ranked_positions, ring_offsets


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


def ring(world: GridMap[Point], center: Point, radius: int, *, clockwise: bool = True) -> Iterator[Point]:
    """Visit from north, including square corners; skip off-map positions."""
    if radius < 0:
        raise ValueError("Ring radius must be nonnegative")
    if radius == 0:
        yield center
        return
    for dx, dy in ring_offsets(radius, clockwise):
        tile = world.tile_at(center.x + dx, center.y + dy)
        if tile is not None:
            yield tile


def within_rank(world: GridMap[Point], center: Point, rank: int) -> Iterator[Point]:
    for tile, _ in tiles_with_rank(world, center, rank):
        yield tile


def tiles_with_rank(world: GridMap[Point], center: Point, rank: int) -> Iterator[tuple[Point, int]]:
    """Spiral order, with duplicate wrapped tiles removed on small maps."""
    for x, y, tile_rank in ranked_positions(world, center, rank):
        tile = center if (x, y) == (center.x, center.y) else world.tile_at(x, y)
        if tile is not None:
            yield tile, tile_rank
