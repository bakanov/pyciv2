"""Map geometry resolved to OpenCiv3 tiles."""
from collections.abc import Iterator

from strategy.grid_geometry import ranked_positions, ring_offsets

from .world import Tile, WorldMap


def ring(world: WorldMap, center: Tile, radius: int, *, clockwise: bool = True) -> Iterator[Tile]:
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


def within_rank(world: WorldMap, center: Tile, rank: int) -> Iterator[Tile]:
    for tile, _ in tiles_with_rank(world, center, rank):
        yield tile


def tiles_with_rank(world: WorldMap, center: Tile, rank: int) -> Iterator[tuple[Tile, int]]:
    """Spiral order, with duplicate wrapped tiles removed on small maps."""
    for x, y, tile_rank in ranked_positions(world, center, rank):
        tile = center if (x, y) == (center.x, center.y) else world.tile_at(x, y)
        if tile is not None:
            yield tile, tile_rank
