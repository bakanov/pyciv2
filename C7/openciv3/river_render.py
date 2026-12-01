"""Civ III river junction sprites, ported from the original RiverLayer."""
from dataclasses import dataclass

from .hydrology import is_water
from .map_view import MapCamera
from .world import Tile, WorldMap


def river_sprite(north: Tile | None, east: Tile | None, south: Tile | None,
                 west: Tile | None) -> tuple[str, int] | None:
    def edge(tile: Tile | None, bit: int) -> bool:
        return tile is not None and bool(tile.river_connections & (1 << bit))

    def corner(tile: Tile | None, bit: int) -> bool:
        return tile is not None and bool(tile.bonuses & (1 << bit))

    index = (int(edge(north, 5) or edge(west, 1))
             | int(edge(east, 7) or edge(north, 3)) << 1
             | int(edge(west, 3) or edge(south, 7)) << 2
             | int(edge(south, 1) or edge(east, 5)) << 3)
    if index == 0 and not (corner(north, 11) or corner(east, 9)
                           or corner(west, 10) or corner(south, 8)):
        return None
    water = any(tile is not None and is_water(tile) for tile in (north, east, south, west))
    # Single-ended inland rivers use the broad sheet; its narrow counterpart
    # contains a delta at each of these four indices. Index zero is the oasis.
    key = "terrain.river" if index in (1, 2, 4, 8) and not water else "terrain.river_delta"
    return key, index


@dataclass(frozen=True)
class RiverDraw:
    texture: str
    sprite: int
    x: float
    y: float


def river_draws(world: WorldMap, camera: MapCamera,
                known: set[tuple[int, int]] | None = None) -> list[RiverDraw]:
    result = []
    for tile, x, y in camera.visible_tiles(world):
        if known is not None and (tile.x, tile.y) not in known:
            continue
        sprite = river_sprite(world.tile_at(x + 1, y - 1), world.tile_at(x + 2, y),
                              world.tile_at(x + 1, y + 1), tile)
        if sprite is not None:
            texture, index = sprite
            sx, sy = camera.screen_position(x, y)
            result.append(RiverDraw(texture, index, sx, sy - 32 * camera.zoom))
    return result
