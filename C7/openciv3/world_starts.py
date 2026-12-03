"""Scored, progressively relaxed starting locations for generated worlds."""
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from strategy.grid_geometry import distance
from .world_grid import within_rank
from .hydrology import is_water, river_edges
from strategy.random import MapRandom, seed32
from .rules import Resource, ResourceKind, Yield
from .world import Overlay, Tile, WorldMap, shuffled_tiles

Point = tuple[int, int]


class StartTerrain(Protocol):
    @property
    def allow_cities(self) -> bool: ...


@dataclass(frozen=True)
class StartLocations:
    points: tuple[Point, ...]
    requested: int

    @property
    def complete(self) -> bool:
        return len(self.points) == self.requested


def score_locations(world: WorldMap, terrains: Sequence[StartTerrain],
                    tile_yield: Callable[[Tile], Yield], *, workable_rank: int = 2) -> dict[Point, int]:
    """Score with yields supplied for the default government and no known techs."""
    if workable_rank < 1:
        raise ValueError('Workable rank must be positive')
    values: dict[Point, int] = {}
    for tile in world.tiles:
        value = tile_yield(tile)
        values[tile.x, tile.y] = (4 * value.commerce + 12 * value.shields + 20 * value.food
                                - (50 if tile.overlays & Overlay.BARBARIAN_CAMP else 0))
    scores: dict[Point, int] = {}
    for tile in world.tiles:
        if not terrains[tile.overlay_terrain].allow_cities or tile.overlays & Overlay.BARBARIAN_CAMP:
            continue
        immediate = within_rank(world, tile, 1)
        score = sum(values[n.x, n.y] + (30 if is_water(n) else 0) for n in immediate)
        score += sum(values[n.x, n.y] for n in within_rank(world, tile, workable_rank))
        if river_edges(world, tile):
            score += 35
        score += sum(n.continent == tile.continent for n in within_rank(world, tile, 4))
        if score > 0:
            scores[tile.x, tile.y] = score
    return scores


def choose_starts(world: WorldMap, resources: Sequence[Resource], terrains: Sequence[StartTerrain],
                  tile_yield: Callable[[Tile], Yield], *, workable_rank: int = 2) -> StartLocations:
    if world.civilization_count < 0 or world.civilization_distance < 0 or any(t.continent < 0 for t in world.tiles):
        raise ValueError('Starting locations require labeled continents and nonnegative settings')
    scores = score_locations(world, terrains, tile_yield, workable_rank=workable_rank)
    # Python's stable sort preserves the original row-order tie break.
    candidates = sorted((t for t in world.tiles if (t.x, t.y) in scores),
                        key=lambda t: -scores[t.x, t.y])
    sizes = Counter(t.continent for t in world.tiles)
    luxuries = Counter(t.continent for t in world.tiles if not is_water(t) and t.resource >= 0
                       and resources[t.resource].kind == ResourceKind.LUXURY)
    selected: list[Tile] = []
    selected_points: set[Point] = set()
    counts: Counter[int] = Counter()
    for attempt in range(10):
        minimum_size = 81 if attempt < 3 else 40 if attempt < 6 else -1
        minimum_distance = world.civilization_distance
        if attempt > 2:
            minimum_distance //= 2
        if attempt > 3:
            minimum_distance = max(minimum_distance - attempt, 3)
        for tile in candidates:
            if len(selected) == world.civilization_count:
                break
            if (tile.x, tile.y) in selected_points or sizes[tile.continent] <= minimum_size:
                continue
            if attempt < 2 and counts[tile.continent] >= luxuries[tile.continent]:
                continue
            if any(start.continent == tile.continent and distance(world, start, tile) < minimum_distance
                   for start in selected):
                continue
            selected.append(tile)
            selected_points.add((tile.x, tile.y))
            counts[tile.continent] += 1
        if len(selected) == world.civilization_count:
            break
    selected = shuffled_tiles(MapRandom(seed32(world.seed + 0x1337)), selected)
    return StartLocations(tuple((t.x, t.y) for t in selected), world.civilization_count)
