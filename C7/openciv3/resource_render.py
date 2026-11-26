"""Resource icons visible to the map's controlling player."""
from dataclasses import dataclass

from .map_view import MapCamera
from .rules import Resource
from .world import WorldMap


@dataclass(frozen=True)
class ResourceDraw:
    icon: int
    x: float
    y: float


def resource_draws(world: WorldMap, camera: MapCamera, resources: tuple[Resource, ...],
                   known_technologies: set[int], known_tiles: set[tuple[int, int]] | None,
                   *, show_undiscovered: bool = False) -> list[ResourceDraw]:
    result = []
    for tile, x, y in camera.visible_tiles(world):
        if known_tiles is not None and (tile.x, tile.y) not in known_tiles:
            continue
        if tile.resource < 0:
            continue
        if tile.resource >= len(resources):
            raise ValueError(f"Tile ({tile.x}, {tile.y}) has invalid resource {tile.resource}")
        resource = resources[tile.resource]
        if not show_undiscovered and resource.prerequisite >= 0 and resource.prerequisite not in known_technologies:
            continue
        sx, sy = camera.screen_position(x, y)
        result.append(ResourceDraw(resource.icon, sx - 25 * camera.zoom, sy - 25 * camera.zoom))
    return result
