"""Assign Civ III base-terrain sheets and 81-cell junction indices."""
from dataclasses import replace

from strategy.random import MapRandom, seed32
from .world import Tile, WorldMap

# First/middle terrains for the six sheets used for junctions. Every remaining
# terrain takes the third weight, matching the original four-terrain fallback.
_PAIRS = {0: (3, 2), 1: (1, 2), 2: (0, 2), 3: (0, 1), 4: (0, 2), 6: (11, 12)}


def texture_for_junction(terrains: tuple[int, int, int, int], random: MapRandom) -> tuple[int, int]:
    """Return sheet/index for N, NW, NE, center; flood plains render as desert."""
    if any(t not in (0, 1, 2, 3, 4, 11, 12, 13) for t in terrains):
        raise ValueError('Unsupported base terrain for texture assignment')
    normalized = tuple(0 if t == 4 else t for t in terrains)
    kinds = set(normalized)
    sheet = 0
    if kinds <= {11, 12, 13}:
        if kinds == {13}:
            return 8, random.next(81)
        if kinds == {12}:
            return 7, random.next(81)
        sheet = 6
    elif 3 in kinds:
        sheet = 0
    elif len(kinds) >= 3:
        sheet = 4 if 11 not in kinds else 3 if 2 not in kinds else 1 if 0 not in kinds else 2
    elif len(kinds) == 2:
        if kinds in ({2, 11}, {1, 11}, {1, 2}):
            sheet = 1
        elif kinds in ({0, 11}, {0, 1}):
            sheet = 3
        elif kinds == {0, 2}:
            sheet = 2
        else:
            raise ValueError('Unsupported land/water texture junction')
    else:
        sheet = {2: 2, 1: 1, 0: 4}[normalized[0]]
    first, middle = _PAIRS[sheet]
    index = sum((0 if terrain == first else 1 if terrain == middle else 2) * weight
                for terrain, weight in zip(normalized, (1, 3, 9, 27)))
    return sheet, index


def assign_textures(world: WorldMap) -> WorldMap:
    random = MapRandom(seed32(world.seed + 0xebac))

    def terrain(tile: Tile | None) -> int:
        return 11 if tile is None else tile.base_terrain

    tiles = []
    for tile in world.tiles:
        junction = (terrain(world.tile_at(tile.x, tile.y - 2)),
                    terrain(world.tile_at(tile.x - 1, tile.y - 1)),
                    terrain(world.tile_at(tile.x + 1, tile.y - 1)), tile.base_terrain)
        sheet, index = texture_for_junction(junction, random)
        tiles.append(replace(tile, texture_file=sheet, texture_index=index))
    return replace(world, tiles=tuple(tiles))
