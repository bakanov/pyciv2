"""Civilization border geometry, color assignment, and template recoloring."""
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .cities import City
from .map_view import MapCamera
from .players import Player
from .terrain_features import HILLY, hill_connection, tile_id
from .world import WorldMap


def _assign_player_color(colors: dict[int, int], player: Player) -> dict[int, int]:
    colors[player.civilization] = (player.secondary_color if player.primary_color in colors.values()
                                   else player.primary_color)
    return colors


def player_colors(players: Sequence[Player]) -> dict[int, int]:
    colors: dict[int, int] = {}
    included = [player for player in players if player.included]
    for player in included:
        colors = _assign_player_color(colors, player)
    for player in included:
        current = colors[player.civilization]
        if list(colors.values()).count(current) > 1:
            del colors[player.civilization]
            colors = _assign_player_color(colors, player)
    return colors


def recolor_border(rgba: bytes, color: tuple[int, int, int]) -> bytes:
    if len(rgba) % 4 or any(not 0 <= value <= 255 for value in color):
        raise ValueError('Invalid RGBA buffer or border color')
    pixels = bytearray(rgba)
    for i in range(0, len(pixels), 4):
        if pixels[i] == 0xEC and pixels[i + 1] == 0xFF and pixels[i + 2] == 0:
            for channel in range(3):
                pixels[i + channel] = color[channel]
        elif pixels[i] == 0xFF and pixels[i + 1] == 0 and pixels[i + 2] == 0:
            for channel in range(3):
                pixels[i + channel] = int(color[channel] * 0.8)
    return bytes(pixels)


@dataclass(frozen=True)
class BorderDraw:
    owner: int
    direction: str
    hilly: bool
    x: float
    y: float


def border_draws(world: WorldMap, camera: MapCamera, cities: Sequence[City],
                 ownership: Mapping[tuple[int, int], int], seed: int,
                 known: set[tuple[int, int]], *, flat: bool = False) -> list[BorderDraw]:
    owners = {city.id: city.owner for city in cities}
    def owner(x: int, y: int) -> int | None:
        tile = world.tile_at(x, y)
        city = ownership.get((tile.x, tile.y)) if tile is not None else None
        return owners[city] if city is not None else None
    result = []
    for tile, x, y in camera.visible_tiles(world):
        civilization = owner(x, y)
        if civilization is None or (tile.x, tile.y) not in known:
            continue
        for direction, dx, dy in (('NORTHEAST', 1, -1), ('NORTHWEST', -1, -1),
                                   ('SOUTHEAST', 1, 1), ('SOUTHWEST', -1, 1)):
            if owner(x + dx, y + dy) == civilization:
                continue
            neighbor = world.tile_at(x + dx, y + dy)
            hilly = (not flat and tile.overlay_terrain in HILLY and neighbor is not None
                     and neighbor.overlay_terrain in HILLY
                     and hill_connection(tile_id(world, tile), tile_id(world, neighbor), seed))
            sx, sy = camera.screen_position(x, y)
            result.append(BorderDraw(civilization, direction, hilly, sx - 64 * camera.zoom,
                                     sy - (36 + 72 * 0.055) * camera.zoom))
    return result
