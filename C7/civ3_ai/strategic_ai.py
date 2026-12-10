"""Long-term expansion, exploration, and war-priority decisions.

Every 15–24 turns, weighted random ranking selects priorities using only the
civilization's current state. Expansion dominates early; exhausted land and a
paid military can trigger a border/strength-based war evaluation. All random
choices use the injected RNG so saves and replays remain deterministic.
"""
from dataclasses import dataclass
from random import Random

from openciv3.diplomacy_actions import WarDeclaration, declare_war_state
from openciv3.game_state import GameState
from strategy.grid_geometry import distance
from openciv3.player_economy import unit_support
from openciv3.players import Player, StrategicPriority
from .settler_locations import settlement_scores
from openciv3.unit_missions import reserved_settlements
from openciv3.unit_turns import max_hit_points


@dataclass(frozen=True)
class StrategyUpdate:
    priorities: tuple[StrategicPriority, ...]
    weights: tuple[tuple[StrategicPriority, float], ...]
    declaration: WarDeclaration | None


def military_strength(game: GameState, owner: int) -> int:
    total = 4
    for unit in game.units:
        if unit.owner == owner:
            kind = game.scenario.rules.units[unit.prototype]
            total += max_hit_points(game, unit) * (kind.attack * 3 + kind.defense * 2) + kind.bombard_strength
    return total


def available_land_score(game: GameState, player: Player) -> float:
    city = next((city for city in game.cities if city.owner == player.civilization), None)
    if city is None:
        return 0.0
    scores = settlement_scores(game, player, (city.x, city.y), reserved=reserved_settlements(game, player.civilization))
    return 2 * len(scores) + sum(score / 10 for score in scores.values())


def opponent_scores(game: GameState, owner: int) -> dict[int, float]:
    cities = {city.id: city for city in game.cities}
    border: dict[int, set[tuple[int, int]]] = {}
    for tile in game.world.tiles:
        claim = game.ownership.get((tile.x, tile.y))
        if claim is None or cities[claim].owner != owner:
            continue
        for neighbor in game.world.neighbors(tile):
            adjacent = game.ownership.get((neighbor.x, neighbor.y))
            if adjacent is not None:
                border.setdefault(cities[adjacent].owner, set()).add((neighbor.x, neighbor.y))
    own_centers = [game.world.tile_at(city.x, city.y) for city in game.cities if city.owner == owner]
    strength = military_strength(game, owner)
    scores: dict[int, float] = {}
    for player in game.players:
        other = player.civilization
        if other == owner or player.barbarian or not player.included or player.defeated or game.diplomacy.locked_peace(owner, other):
            continue
        centers = [game.world.tile_at(city.x, city.y) for city in game.cities if city.owner == other]
        nearest = min((distance(game.world, first, second) for first in own_centers for second in centers
                       if first is not None and second is not None and first.continent == second.continent), default=2**31-1)
        scores[other] = (len(border.get(other, set())) - nearest) * strength / military_strength(game, other)
    return scores


def rank_priorities(weights: tuple[tuple[StrategicPriority, float], ...], rng: Random) -> tuple[StrategicPriority, ...]:
    # The legacy ascending sort retains all three registered priorities. Clamp
    # negative late-game weights and select zero-weight leftovers once, rather
    # than returning duplicate fallback WarPriority objects.
    pending = sorted(weights, key=lambda item: item[1])
    ranked: list[StrategicPriority] = []
    while pending:
        total = sum(max(0.0, weight) for _, weight in pending)
        draw = rng.random() * total
        selected = len(pending) - 1
        for index, (_, weight) in enumerate(pending):
            draw -= max(0.0, weight)
            if draw < 0:
                selected = index
                break
        ranked.append(pending.pop(selected)[0])
    return tuple(ranked)


def reevaluate_priorities_state(game: GameState, player: Player, *, rng: Random,
                                automated_human: bool = False,
                                opportunistic_wars: bool = True) -> tuple[GameState, Player, StrategyUpdate | None]:
    if (game.is_human_controlled(player) and not automated_human) or player.barbarian or player.defeated or not player.included:
        raise ValueError('Strategic priorities require an active AI civilization')
    if player.turns_until_priority_reevaluation > 0:
        player.turns_until_priority_reevaluation -= 1
        return game, player, None
    own_cities = [city for city in game.cities if city.owner == player.civilization]
    percent = game.turn * 100 // 540
    founding_colony = len(own_cities) < 2 and not game.plans_village(player.civilization)
    land = 0.0 if founding_colony else available_land_score(game, player)
    expansion = 1000.0 if founding_colony else land * ((25 - percent) / 5 if percent < 25 else 1)
    war = 0.0
    declaration = None
    if len(own_cities) >= 2:
        if any(left == player.civilization and relationship.at_war for (left, _), relationship in game.diplomacy.relationships.items()):
            war = 1000.0
        elif opportunistic_wars and land < 1 and unit_support(game, player).cost > 0:
            opponents = opponent_scores(game, player.civilization)
            if opponents:
                opponent = max(opponents, key=lambda other: opponents[other])
                game, war_declaration = declare_war_state(game, player.civilization, opponent, rng=rng)
                declaration = war_declaration
                war = 1000.0
    weights: tuple[tuple[StrategicPriority, float], ...] = (('expansion', expansion), ('exploration', float(100 - 2 * percent)), ('war', war))
    player.strategic_priorities = rank_priorities(weights, rng)
    player.turns_until_priority_reevaluation = 15 + rng.randrange(10)
    for index in range(len(game.units)):
        unit = game.units[index]
        if unit.owner == player.civilization:
            unit.fortified = False
            game.units[index] = unit
    return game, player, StrategyUpdate(player.strategic_priorities, weights, declaration)


def reevaluate_priorities(game: GameState, player: Player, *, rng: Random,
                          automated_human: bool = False) -> StrategyUpdate | None:
    _, _, update = reevaluate_priorities_state(game, player, rng=rng, automated_human=automated_human)
    return update
