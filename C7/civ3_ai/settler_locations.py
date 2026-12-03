"""Known-continent settlement candidates and terrain-yield scoring."""
from dataclasses import dataclass

from openciv3.game_state import GameState
from strategy.grid_geometry import distance
from openciv3.world_grid import tiles_with_rank
from openciv3.hydrology import is_water, river_edges
from openciv3.players import Player
from openciv3.rules import ResourceKind
from openciv3.world import Overlay, Tile
from openciv3.yields import tile_yield

Point = tuple[int, int]


@dataclass(frozen=True)
class SettlerWeights:
    distance_radius: int = 4
    distance_penalty: float = -2
    food: float = 5
    shields: float = 3
    commerce: float = 2
    hills: float = 10
    luxury: float = 15
    strategic: float = 20
    water: float = 10


def settlement_scores(game: GameState, player: Player, start: Point, *,
                      reserved: frozenset[Point], excluded: frozenset[Point] = frozenset(),
                      weights: SettlerWeights = SettlerWeights(), workable_rank: int | None = None) -> dict[Point, float]:
    """Score sites, with this player's settler destinations supplied explicitly.

    Like legacy planning, same-continent candidates are not path-tested yet.
    Unknown surrounding tiles contribute yields; only the candidate must be known.
    """
    world, rules = game.world, game.scenario.rules
    if workable_rank is None:
        workable_rank = rules.workable_rank
    origin = world.tile_at(*start)
    if origin is None or workable_rank < 1:
        raise ValueError('Invalid settlement origin or workable radius')
    blocked: set[Point] = set(excluded)

    exclusions = [(city.x, city.y, False) for city in game.cities]
    exclusions.extend((point[0], point[1], True) for point in reserved)
    for x, y, land_only in exclusions:
        center = world.tile_at(x, y)
        if center is None:
            raise ValueError('Invalid city or reserved destination')
        blocked.add((center.x, center.y))
        first = [tile for tile in world.neighbors(center) if not land_only or not is_water(tile)]
        for tile in first:
            blocked.add((tile.x, tile.y))
            blocked.update((other.x, other.y) for other in world.neighbors(tile) if not land_only or not is_water(other))
    memo: dict[Point, float] = {}
    civilization = game.scenario.civilizations[player.civilization]
    known = game.visibility[player.civilization].known
    rank_weights = [(workable_rank - rank + 1) / workable_rank for rank in range(workable_rank + 1)]

    def yield_score(tile: Tile) -> float:
        point = (tile.x, tile.y)
        if point not in memo:
            value = tile_yield(tile, player, civilization, rules,
                               river=bool(river_edges(world, tile)))
            score = value.food * weights.food + value.shields * weights.shields + value.commerce * weights.commerce
            if tile.resource >= 0:
                resource = rules.resources[tile.resource]
                if resource.prerequisite < 0 or resource.prerequisite in player.known_technologies:
                    if resource.kind == ResourceKind.LUXURY:
                        score += weights.luxury
                    elif resource.kind == ResourceKind.STRATEGIC:
                        score += weights.strategic
            memo[point] = score
        return memo[point]

    scores: dict[Point, float] = {}
    for tile in world.tiles:
        point = (tile.x, tile.y)
        if (point not in known or point in blocked or tile.continent != origin.continent
                or not rules.terrains[tile.overlay_terrain].allow_cities or tile.overlays & Overlay.BARBARIAN_CAMP):
            continue
        score = yield_score(tile)
        for other, rank in tiles_with_rank(world, tile, workable_rank):
            if rank > 0:
                score += yield_score(other) * rank_weights[rank]
        if tile.base_terrain == 5:
            score += weights.hills
        if any(is_water(other) for other in world.neighbors(tile)):
            score += weights.water
        score += rules.terrains[tile.base_terrain].defense_bonus / 100 * 20
        before_distance = score
        separation = distance(world, origin, tile)
        if separation > weights.distance_radius:
            score += weights.distance_penalty * separation
        if before_distance > 0 and score <= 0:
            score = 1
        if score > 0:
            scores[point] = score
    return scores


def count_open_sites(game: GameState, scores: dict[Point, float]) -> int:
    remaining = set(scores)
    count = 0
    for point in sorted(scores, key=lambda point: scores[point], reverse=True):
        if point not in remaining:
            continue
        count += 1
        tile = game.world.tile_at(*point)
        if tile is None:
            raise ValueError('Invalid settlement candidate')
        remaining.difference_update((other.x, other.y) for other in game.world.neighbors(tile))
    return count
