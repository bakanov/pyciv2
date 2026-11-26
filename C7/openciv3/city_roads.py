"""City-center connections to neighboring roads and railroads."""
from dataclasses import replace
from collections.abc import Iterable

from .cities import City
from .players import Player
from .rules import RuleCatalog
from .world import Overlay, WorldMap


def connect_city_roads(world: WorldMap, cities: Iterable[City], players: list[Player],
                       rules: RuleCatalog) -> WorldMap:
    """Apply the legacy city road callbacks in city order.

    Call on initialization, founding, or discovery of a road-building technology.
    This only updates transport overlays; clearing a newly founded city's other
    improvements and vegetation belongs to the city lifecycle.
    """
    from .worker_rules import improvement_for

    jobs = tuple((improvement_for(job), job.prerequisite) for job in rules.worker_jobs)
    tiles = list(world.tiles)
    changed = False
    for city in cities:
        center = world.tile_at(city.x, city.y)
        if center is None:
            raise ValueError(f"City {city.id} has no map tile")
        index = center.y * (world.width // 2) + center.x // 2
        center = tiles[index]
        neighbors = [tiles[t.y * (world.width // 2) + t.x // 2] for t in world.neighbors(center)]
        overlays = center.overlays
        known = players[city.owner].known_technologies
        available = {improvement for improvement, tech in jobs if tech < 0 or tech in known}
        if Overlay.RAILROAD in available and any(t.overlays & Overlay.RAILROAD for t in neighbors):
            overlays = (overlays & ~Overlay.ROAD) | Overlay.RAILROAD
        elif (Overlay.ROAD in available and not overlays & (Overlay.ROAD | Overlay.RAILROAD)
                and any(t.overlays & (Overlay.ROAD | Overlay.RAILROAD) for t in neighbors)):
            overlays |= Overlay.ROAD
        if overlays != center.overlays:
            tiles[index] = replace(center, overlays=overlays)
            changed = True
    return replace(world, tiles=tuple(tiles)) if changed else world
