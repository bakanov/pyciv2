"""Isometric camera and base-terrain draw planning, independent of Godot."""
from dataclasses import dataclass
from math import floor

from .world import Tile, WorldMap


def tile_coordinates(x: float, y: float) -> tuple[int, int]:
    """Pick a staggered diamond from a position measured in half-tile cells."""
    column, row = floor(x), floor(y)
    fx, fy = x - column, y - row
    if (column % 2) != (row % 2):
        if fy > fx:
            column -= 1
        else:
            row -= 1
    elif fy < 1 - fx:
        column -= 1
        row -= 1
    return column, row


@dataclass
class MapCamera:
    width: int
    height: int
    wrap_x: bool
    wrap_y: bool
    viewport_width: float
    viewport_height: float
    x: float = 0
    y: float = 0
    zoom: float = 1

    def set_location(self, x: float, y: float, *, absolute: bool = False, snap: bool = False) -> None:
        if not absolute:
            dx = 64 * (self.width + 1) * self.zoom - self.viewport_width
            dy = 32 * (self.height + 1) * self.zoom - self.viewport_height
            if not self.wrap_x:
                x = min(max(x, min(0, dx)), max(0, dx))
            if not self.wrap_y:
                lower, upper = (-70, dy + 140) if dy >= 0 else (dy, 0)
                y = min(max(y, lower), upper)
        self.x, self.y = (float(round(x)), float(round(y))) if snap else (x, y)

    def set_zoom(self, zoom: float, anchor_x: float, anchor_y: float) -> None:
        zoom = min(4.0, max(0.1, zoom))
        ratio = zoom / self.zoom
        self.zoom = zoom
        self.set_location((self.x + anchor_x) * ratio - anchor_x,
                          (self.y + anchor_y) * ratio - anchor_y)

    def screen_position(self, x: int, y: int, *, center: bool = True) -> tuple[float, float]:
        offset = int(center)
        return ((x + offset) * 64 * self.zoom - self.x,
                (y + offset) * 32 * self.zoom - self.y)

    def pick(self, x: float, y: float) -> tuple[int, int]:
        return tile_coordinates((x + self.x) / (64 * self.zoom), (y + self.y) / (32 * self.zoom))

    def center_on(self, x: int, y: int) -> None:
        self.set_location((x + 1) * 64 * self.zoom - self.viewport_width / 2,
                          (y + 1) * 32 * self.zoom - self.viewport_height / 2, snap=True)

    def center_if_outside_focus(self, x: int, y: int) -> bool:
        width, height = self.viewport_width, self.viewport_height
        if width <= 0 or height <= 0:
            return False
        sx, sy = self.screen_position(x, y)
        dx, dy = sx - width / 2, sy - height / 2
        if self.wrap_x:
            period = self.width * 64 * self.zoom
            dx -= round(dx / period) * period
        if self.wrap_y:
            period = self.height * 32 * self.zoom
            dy -= round(dy / period) * period
        if (dx / width) ** 2 + (dy / height) ** 2 <= 0.3 ** 2:
            return False
        self.center_on(x, y)
        return True

    def visible_tiles(self, world: WorldMap) -> list[tuple[Tile, int, int]]:
        """Keep virtual positions so wrapped copies can appear more than once."""
        x0, y0 = self.pick(0, 0)
        left, top = x0 - 2, y0 - 2
        right = x0 + int(2 + self.viewport_width / (64 * self.zoom))
        bottom = y0 + int(4 + self.viewport_height / (32 * self.zoom))
        result = []
        for y in range(top, bottom):
            for x in range(left + (y - top) % 2, right, 2):
                tile = world.tile_at(x, y)
                if tile is not None:
                    result.append((tile, x, y))
        return result


def tile_info_coverage(
    camera: MapCamera, screen_x: float, screen_y: float,
) -> tuple[frozenset[tuple[int, int]], frozenset[tuple[int, int]]]:
    """World-image copies obscured by the panel and by the edge of its cutout."""
    x, y = camera.pick(screen_x, screen_y)
    covered = frozenset(((x, y), (x - 1, y + 1), (x, y + 2), (x + 1, y + 1)))
    labels = frozenset(((x - 1, y - 1), (x, y - 2), (x + 1, y - 1)))
    return covered, labels


@dataclass(frozen=True)
class TerrainDraw:
    sheet: int
    sprite: int
    x: float
    y: float


def terrain_draws(world: WorldMap, camera: MapCamera,
                  known: set[tuple[int, int]] | None = None) -> list[TerrainDraw]:
    """Base sprites above/south of a tile together cover its full diamond.

    Fog edge masking belongs to the later fog layer, as in the original renderer.
    Deduplicate virtual coordinates, while retaining repeated wrapped copies.
    """
    positions: dict[tuple[int, int], Tile] = {}
    for tile, x, y in camera.visible_tiles(world):
        if known is not None and (tile.x, tile.y) not in known:
            continue
        for dx, dy in ((0, 0), (0, 2), (-1, 1), (1, 1)):
            neighbor = world.tile_at(x + dx, y + dy)
            if neighbor is not None:
                positions[x + dx, y + dy] = neighbor
    result = []
    for (x, y), tile in positions.items():
        sx, sy = camera.screen_position(x, y)
        result.append(TerrainDraw(tile.texture_file, tile.texture_index,
                                  sx - 64 * camera.zoom, sy - 64 * camera.zoom))
    return sorted(result, key=lambda draw: draw.sheet)
