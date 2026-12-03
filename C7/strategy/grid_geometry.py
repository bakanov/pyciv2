"""Coordinate traversal for wrapped, staggered grids."""
from collections.abc import Iterator
from typing import Protocol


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


def ring_offsets(radius: int, clockwise: bool) -> Iterator[tuple[int, int]]:
    x, y = 0, -2 * radius
    directions = ((1, 1), (-1, 1), (-1, -1), (1, -1)) if clockwise else ((-1, 1), (1, 1), (1, -1), (-1, -1))
    for dx, dy in directions:
        for _ in range(2 * radius):
            yield x, y
            x, y = x + dx, y + dy


def _rank_offsets(rank: int) -> tuple[tuple[int, int, int], ...]:
    offsets: list[tuple[int, int, int]] = []
    for radius in range(1, rank + 1):
        for dx, dy in ring_offsets(radius, clockwise=True):
            distance = (abs(dx) + abs(dy)) // 2 + abs(abs(dx) - abs(dy)) // 4
            if distance <= rank:
                offsets.append((dx, dy, distance))
    return tuple(offsets)


_COMMON_RANK_OFFSETS = tuple(_rank_offsets(rank) for rank in range(5))


def ranked_positions(world: DistanceMap, center: GridPoint, rank: int) -> Iterator[tuple[int, int, int]]:
    """Visit each position once in spiral order, using wrapped border distance."""
    if rank < 0:
        raise ValueError("Border rank must be nonnegative")
    if (not world.wrap_x or world.width > 4 * rank) and (not world.wrap_y or world.height > 4 * rank):
        yield center.x, center.y, 0
        offsets = _COMMON_RANK_OFFSETS[rank] if rank < len(_COMMON_RANK_OFFSETS) else _rank_offsets(rank)
        for dx, dy, tile_rank in offsets:
            yield center.x + dx, center.y + dy, tile_rank
        return

    seen: set[tuple[int, int]] = {(center.x, center.y)}
    yield center.x, center.y, 0
    for radius in range(1, rank + 1):
        for dx, dy in ring_offsets(radius, clockwise=True):
            x = center.x + dx
            y = center.y + dy
            if world.wrap_x:
                x %= world.width
            if world.wrap_y:
                y %= world.height
            point = (x, y)
            if point in seen:
                continue
            distance_x = abs(axis_delta(x, center.x, world.width, world.wrap_x))
            distance_y = abs(axis_delta(y, center.y, world.height, world.wrap_y))
            tile_rank = (distance_x + distance_y) // 2 + abs(distance_x - distance_y) // 4
            if tile_rank <= rank:
                seen.add(point)
                yield x, y, tile_rank
