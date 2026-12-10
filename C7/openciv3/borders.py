"""Cultural claim geometry and pairwise ownership conflict resolution."""
from collections.abc import Iterator, Mapping

from .cities import City
from strategy.grid_geometry import distance, rank_distance
from .world_grid import ring, within_rank
from .world import Tile, WorldMap


def expansion_level(city: City) -> int:
    # Integer arithmetic avoids rounding at powers of ten for large cultures.
    culture = max(1, city.culture.get(city.owner, 0))
    level = 1
    while culture >= 10:
        culture //= 10
        level += 1
    # A village's founding radius is a minimum even if its owner has no culture yet.
    return max(level, city.border_level) if city.is_village else level


def city_tile(world: WorldMap, city: City) -> Tile:
    tile = world.tile_at(city.x, city.y)
    if tile is None:
        raise ValueError(f"City {city.id} is outside the map")
    return tile


def natural_claims(world: WorldMap, city: City, ocean_terrain: int) -> Iterator[Tile]:
    center = city_tile(world, city)
    for tile in within_rank(world, center, expansion_level(city)):
        if tile.base_terrain != ocean_terrain or rank_distance(world, center, tile) <= 2:
            yield tile


def resolve_claim(world: WorldMap, first: City, second: City, disputed: Tile,
                  culture_per_turn: Mapping[int, int]) -> City:
    """Match GameData.ResolveTileOwnershipConflict, including north/CCW ties.

    Culture rates must include effective buildings and any culture production;
    callers supply them rather than substituting raw building totals here.
    """
    if first.id == second.id:
        return first
    a, b = city_tile(world, first), city_tile(world, second)
    a_rank, b_rank = rank_distance(world, a, disputed), rank_distance(world, b, disputed)
    a_in_range = a_rank <= expansion_level(first) + 1
    b_in_range = b_rank <= expansion_level(second) + 1
    if a_in_range != b_in_range:
        return first if a_in_range else second
    if a_rank != b_rank:
        return first if a_rank < b_rank else second
    a_culture = first.culture.get(first.owner, 0) + culture_per_turn[first.id]
    b_culture = second.culture.get(second.owner, 0) + culture_per_turn[second.id]
    if a_culture != b_culture:
        return first if a_culture > b_culture else second
    # The legacy engine does not track founding age; it proceeds to spatial ties.
    a_ring, b_ring = distance(world, disputed, a), distance(world, disputed, b)
    for radius in range(min(a_ring, b_ring), max(a_ring, b_ring) + 1):
        if radius <= 0:
            continue
        for tile in ring(world, disputed, radius, clockwise=False):
            if tile == a:
                return first
            if tile == b:
                return second
    return first if first.id < second.id else second


def calculate_ownership(world: WorldMap, cities: list[City], ocean_terrain: int,
                        culture_per_turn: Mapping[int, int]) -> dict[tuple[int, int], int]:
    """Initialize natural claims and opposing-edge gap claims for a fresh map.

    Explored terrain and unit visibility are separate from ownership. Every gap
    candidate is adjacent to a claim, and thus visible from claimed territory.
    """
    active = {city.id: city for city in cities if city.size > 0}
    owners: dict[tuple[int, int], int] = {}
    for city in active.values():
        center = city_tile(world, city)
        owners[(center.x, center.y)] = city.id
        for tile in natural_claims(world, city, ocean_terrain):
            point = (tile.x, tile.y)
            previous = owners.get(point)
            owners[point] = city.id if previous is None else resolve_claim(
                world, active[previous], city, tile, culture_per_turn).id
    # A gap claim can close another gap. Resolve each pass from the same
    # ownership snapshot and revisit only edge neighbors of new claims.
    frontier = set(owners)
    while frontier:
        candidates = {(neighbor.x, neighbor.y): neighbor for x, y in frontier
                      for dx in (-1, 1) for dy in (-1, 1)
                      if (neighbor := world.tile_at(x + dx, y + dy)) is not None
                      and (neighbor.x, neighbor.y) not in owners}
        additions: dict[tuple[int, int], int] = {}
        for point, tile in candidates.items():
            # The northwest/southeast pair takes precedence.
            for dx in (-1, 1):
                a = world.tile_at(tile.x + dx, tile.y - 1)
                b = world.tile_at(tile.x - dx, tile.y + 1)
                if a is None or b is None:
                    continue
                a_owner, b_owner = owners.get((a.x, a.y)), owners.get((b.x, b.y))
                if a_owner is None or b_owner is None:
                    continue
                first, second = active[a_owner], active[b_owner]
                if first.owner != second.owner:
                    continue
                winner = resolve_claim(world, first, second, tile, culture_per_turn)
                if tile.base_terrain == ocean_terrain and rank_distance(world, tile, city_tile(world, winner)) > 2:
                    continue
                additions[point] = winner.id
                break
        owners.update(additions)
        frontier = set(additions)
    return owners
