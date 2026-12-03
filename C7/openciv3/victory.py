"""Implemented legacy victory conditions and score-based winner selection."""
from collections import defaultdict
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from .building_effects import SPACE_RACE_VICTORY, spaceship_parts_built, spaceship_requirements
from .building_rules import BuildingEffect
from .history import turn_score
from .scenario_model import CITY_ELIMINATION, REGICIDE_MODES, REVERSE_CAPTURE_THE_FLAG, VICTORY_POINT_SCORING, WONDER_VICTORY

if TYPE_CHECKING:
    from .game_state import GameState


CULTURAL_VICTORY = 1 << 4


class VictoryKind(Enum):
    DOMINATION = 'domination'
    CONQUEST = 'conquest'
    SPACE_RACE = 'space_race'
    CULTURAL = 'cultural'
    CITY_ELIMINATION = 'city_elimination'
    REGICIDE = 'regicide'
    WONDER = 'wonder'
    VICTORY_POINTS = 'victory_points'
    TIME_LIMIT = 'time_limit'


@dataclass(frozen=True)
class VictoryResult:
    owner: int
    kind: VictoryKind | None
    turn: int | None


@dataclass(frozen=True)
class VictoryStatus:
    owner: int
    rivals_alive: int
    area_percent: int | None
    population_percent: int | None
    score: int
    current_turn_score: int
    turn: int
    culture: int
    largest_city_culture: int
    members: tuple[int, ...]
    victory_points: int


def victory_rank(status: VictoryStatus, *, count_victory_points: bool) -> tuple[int, int]:
    return status.victory_points if count_victory_points else 0, status.score


def victory_alliance(game: 'GameState', owner: int) -> int | None:
    if game.scenario.options.alliance_victory_type == 1:
        return game.diplomacy.membership.get(owner)
    return None


def victory_name(game: 'GameState', owner: int) -> str:
    alliance = victory_alliance(game, owner)
    if alliance is not None:
        return game.diplomacy.alliance_names.get(alliance) or f'Alliance {alliance}'
    return game.scenario.civilizations[owner].name


def victory_statuses(game: 'GameState', *, report_owner: int | None = None) -> tuple[VictoryStatus, ...]:
    """Evaluate living contenders and, on request, the eliminated viewer's standings."""
    groups: dict[int, list[int]] = {}
    alliance_points: dict[int, int] = {}
    for player in game.players_in_order():
        if not player.included or player.barbarian:
            continue
        owner = player.civilization
        alliance = victory_alliance(game, owner)
        if alliance is not None:
            # Earned points stay with the alliance after a member is defeated.
            alliance_points[alliance] = alliance_points.get(alliance, 0) + player.victory_points
        if not player.defeated:
            groups.setdefault(owner if alliance is None else -alliance, []).append(owner)

    standings = [(members, len(groups) - 1) for members in groups.values()]
    if report_owner is not None and 0 <= report_owner < len(game.players):
        player = game.players[report_owner]
        if player.included and player.defeated and not player.barbarian:
            alliance = victory_alliance(game, report_owner)
            rivals = len(groups) - int(alliance is not None and -alliance in groups)
            standings.append(([report_owner], rivals))

    eligible_tiles = [tile for tile in game.world.tiles if tile.base_terrain not in (12, 13)]
    total_population = sum(city.size for city in game.cities)
    result: list[VictoryStatus] = []
    for members, rivals in standings:
        owner = members[0]
        cities = [city for city in game.cities if city.owner in members]
        ids = {city.id for city in cities}
        known: set[tuple[int, int]] = set()
        for member in members:
            known.update(game.visibility[member].known)
        area = sum((tile.x, tile.y) in known and game.ownership.get((tile.x, tile.y)) in ids for tile in eligible_tiles)
        history = [game.history.get(member, []) for member in members]
        culture = [city.culture.get(city.owner, 0) for city in cities]
        player = game.players[owner]
        alliance = victory_alliance(game, owner)
        points = (alliance_points.get(alliance, 0)
                  if alliance is not None and not player.defeated else player.victory_points)
        result.append(VictoryStatus(owner, rivals,
            area * 100 // len(eligible_tiles) if eligible_tiles else None,
            sum(city.size for city in cities) * 100 // total_population if total_population else None,
            sum(records[-1].score for records in history if records),
            sum(turn_score(game, member) for member in members), game.turn,
            sum(culture), max(culture, default=0), tuple(members), points))
    return tuple(result)


def held_victory_locations(game: 'GameState') -> dict[tuple[int, int], int]:
    if not game.scenario.options.victory_flags & VICTORY_POINT_SCORING:
        return {}
    occupants: dict[tuple[int, int], set[int]] = defaultdict(set)
    for unit in game.units:
        player = game.players[unit.owner]
        if (not player.barbarian and player.included and not player.defeated
                and unit.transported_by is None and game.scenario.rules.units[unit.prototype].defense > 0):
            occupants[unit.x, unit.y].add(unit.owner)
    city_owners = {city.id: city.owner for city in game.cities}
    held: dict[tuple[int, int], int] = {}
    for tile in game.world.tiles:
        point = tile.x, tile.y
        owners = occupants.get(point)
        if not tile.victory_point or not owners:
            continue
        if len(owners) == 1:
            held[point] = next(iter(owners))
        else:
            territory_owner = city_owners.get(game.ownership.get(point, -1))
            if territory_owner is not None and territory_owner in owners:
                held[point] = territory_owner
    return held


def score_unit_defeat(game: 'GameState', owner: int, prototype: int) -> None:
    score_unit_defeat_state(game, owner, prototype)


def score_unit_defeat_state(game: 'GameState', owner: int, prototype: int) -> 'GameState':
    if owner == 0 or game.game_over:
        return game
    scoring = game.scenario.victory_point_rules
    if scoring is not None:
        shield_cost = game.scenario.rules.units[prototype].shield_cost
        game.players[owner].victory_points += scoring.unit * max(0, shield_cost) // 10
    return game


def score_victory_locations(game: 'GameState') -> None:
    scoring = game.scenario.victory_point_rules
    if not game.game_over and scoring is not None and scoring.location:
        for owner in held_victory_locations(game).values():
            player = game.players[owner]
            player.victory_points += scoring.location


def can_launch_spaceship(game: 'GameState', owner: int) -> bool:
    if game.game_over or not game.scenario.options.victory_flags & SPACE_RACE_VICTORY:
        return False
    if not 0 < owner < len(game.players) or not game.players[owner].included or game.players[owner].defeated:
        return False
    rules = game.scenario.rules
    required = spaceship_requirements(rules)
    cities = [city for city in game.cities if city.owner == owner]
    built = spaceship_parts_built(rules, cities)
    return bool(required) and any(city.capital for city in cities) and all(
        built.get(index, 0) >= count for index, count in required.items())


def launch_spaceship(game: 'GameState', owner: int) -> VictoryResult:
    _, result = launch_spaceship_state(game, owner)
    return result


def launch_spaceship_state(game: 'GameState', owner: int) -> tuple['GameState', VictoryResult]:
    if not can_launch_spaceship(game, owner):
        raise ValueError('This civilization cannot launch a spaceship')
    return _declare_victory_state(game, owner, VictoryKind.SPACE_RACE)


def _declare_victory_state(game: 'GameState', owner: int, kind: VictoryKind) -> tuple['GameState', VictoryResult]:
    result = VictoryResult(owner, kind, game.turn)
    game.winner = result
    game.game_over = True
    return game, result


def check_victory_point_limit(game: 'GameState', statuses: tuple[VictoryStatus, ...] | None = None) -> VictoryResult | None:
    _, result = check_victory_point_limit_state(game, statuses)
    return result


def check_victory_point_limit_state(
    game: 'GameState', statuses: tuple[VictoryStatus, ...] | None = None,
) -> tuple['GameState', VictoryResult | None]:
    flags = game.scenario.options.victory_flags
    if game.game_over or not flags & (VICTORY_POINT_SCORING | REVERSE_CAPTURE_THE_FLAG):
        return game, None
    points = game.scenario.victory_point_rules
    if points is None:
        return game, None
    if statuses is None:
        statuses = victory_statuses(game)
    leader = max(statuses, key=lambda status: victory_rank(status, count_victory_points=True), default=None)
    if leader is not None and leader.victory_points >= points.limit:
        game, winner = _declare_victory_state(game, leader.owner, VictoryKind.VICTORY_POINTS)
        return game, winner
    return game, None


def check_victory(game: 'GameState') -> VictoryResult | None:
    _, result = check_victory_state(game)
    return result


def check_victory_state(game: 'GameState') -> tuple['GameState', VictoryResult | None]:
    """Declare at most once, after history updates; return only a new declaration.

    AI civilizations launch completed ships at this checkpoint. The human
    player launches from the advisor. Time limit is always enabled.
    """
    if game.game_over:
        return game, None
    flags = game.scenario.options.victory_flags
    if flags & SPACE_RACE_VICTORY:
        for player in game.players_in_order():
            if not game.is_human_controlled(player) and can_launch_spaceship(game, player.civilization):
                game, winner = launch_spaceship_state(game, player.civilization)
                return game, winner
    area_limit, population_limit = game.scenario.domination_limits if flags & 1 else (66, 66)
    candidates: list[tuple[VictoryStatus, VictoryKind]] = []
    statuses = victory_statuses(game)
    points = game.scenario.victory_point_rules
    if points is not None and statuses:
        leader = max(statuses, key=lambda status: victory_rank(status, count_victory_points=True))
        wonders = {index for index, building in enumerate(game.scenario.rules.buildings)
                   if building.effects & BuildingEffect.WONDER}
        if flags & WONDER_VICTORY and wonders and wonders <= game.great_wonders_built:
            game, winner = _declare_victory_state(game, leader.owner, VictoryKind.WONDER)
            return game, winner
    game, point_victory = check_victory_point_limit_state(game, statuses)
    if point_victory is not None:
        return game, point_victory
    city_limit, empire_limit = game.scenario.cultural_limits if flags & CULTURAL_VICTORY else (0, 0)
    for status in statuses:
        if (flags & 1 and status.area_percent is not None and status.population_percent is not None
                and status.area_percent >= area_limit and status.population_percent >= population_limit):
            candidates.append((status, VictoryKind.DOMINATION))
        elif flags & CITY_ELIMINATION and status.rivals_alive == 0:
            candidates.append((status, VictoryKind.CITY_ELIMINATION))
        elif flags & REGICIDE_MODES and status.rivals_alive == 0:
            candidates.append((status, VictoryKind.REGICIDE))
        elif flags & (1 << 3) and status.rivals_alive == 0:
            candidates.append((status, VictoryKind.CONQUEST))
        elif flags & CULTURAL_VICTORY and (
                status.largest_city_culture >= city_limit
                or status.culture >= empire_limit
                and all(status.culture >= 2 * rival.culture for rival in statuses if rival.owner != status.owner)):
            candidates.append((status, VictoryKind.CULTURAL))
        elif game.turn >= game.scenario.options.turn_limit:
            candidates.append((status, VictoryKind.TIME_LIMIT))
    if not candidates:
        return game, None
    # Stable player order breaks equal-score ties, matching the legacy OrderBy.
    status, kind = max(candidates, key=lambda candidate: victory_rank(
        candidate[0], count_victory_points=points is not None))
    game, winner = _declare_victory_state(game, status.owner, kind)
    return game, winner
