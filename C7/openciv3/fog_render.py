"""Fog atlas selection at the northern intersection of each map diamond."""
from dataclasses import dataclass

from .map_view import MapCamera
from .world import WorldMap

Point = tuple[int, int]


def fog_sprite(north: int, west: int, east: int, south: int) -> tuple[int, int] | None:
    """States are unexplored (0), explored (1), and currently active (2)."""
    if any(state not in (0, 1, 2) for state in (north, west, east, south)):
        raise ValueError('Invalid fog visibility state')
    column, row = north + 3 * west, east + 3 * south
    return None if (column, row) == (8, 8) else (column, row)


@dataclass(frozen=True)
class FogDraw:
    column: int
    row: int
    x: float
    y: float


def fog_draws(world: WorldMap, camera: MapCamera, known: set[Point], active: set[Point],
              *, target: Point | None = None, sprite_width: float = 128,
              sprite_height: float = 64) -> list[FogDraw]:
    focused_tile = world.tile_at(*target) if target is not None else None
    focused = (focused_tile.x, focused_tile.y) if focused_tile is not None else None

    def status(x: int, y: int) -> int:
        tile = world.tile_at(x, y)
        if tile is None or (tile.x, tile.y) not in known:
            return 0
        point = (tile.x, tile.y)
        return 2 if point in active or point == focused else 1

    result = []
    for _, x, y in camera.visible_tiles(world):
        sprite = fog_sprite(status(x, y - 2), status(x - 1, y - 1),
                            status(x + 1, y - 1), status(x, y))
        if sprite is not None:
            column, row = sprite
            sx, sy = camera.screen_position(x, y)
            result.append(FogDraw(column, row, sx - sprite_width / 2 * camera.zoom,
                                  sy - sprite_height * camera.zoom))
    return result
