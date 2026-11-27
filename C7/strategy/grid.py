"""Geometry for wrapped, staggered grids with eight neighboring directions."""
from collections.abc import Iterator
from typing import Protocol, TYPE_CHECKING, TypeVar

if TYPE_CHECKING:
    from openciv3.world import Tile, WorldMap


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


def ring(world: 'WorldMap', center: 'Tile', radius: int, *, clockwise: bool = True) -> Iterator['Tile']:
    """Visit from north, including square corners; skip off-map positions."""
    if radius < 0:
        raise ValueError("Ring radius must be nonnegative")
    if radius == 0:
        yield center
        return
    x, y = center.x, center.y - 2 * radius
    directions = ((1, 1), (-1, 1), (-1, -1), (1, -1)) if clockwise else ((-1, 1), (1, 1), (1, -1), (-1, -1))
    for dx, dy in directions:
        for _ in range(2 * radius):
            tile = world.tile_at(x, y)
            if tile is not None:
                yield tile
            x, y = x + dx, y + dy


def within_rank(world: 'WorldMap', center: 'Tile', rank: int) -> Iterator['Tile']:
    """Spiral order, with duplicate wrapped tiles removed on small maps."""
    if rank < 0:
        raise ValueError("Border rank must be nonnegative")
    seen: set[tuple[int, int]] = set()
    for radius in range(rank + 1):
        for tile in ring(world, center, radius):
            point = (tile.x, tile.y)
            if point not in seen and rank_distance(world, center, tile) <= rank:
                seen.add(point)
                yield tile
