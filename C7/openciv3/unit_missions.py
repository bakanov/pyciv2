"""Typed settler destinations and reciprocal escort assignments."""
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from .game_state import GameState
    from .units import Unit

Point = tuple[int, int]


@dataclass
class SettlerMission:
    goal: Literal['build_city', 'join_city']
    destination: Point | None
    escort: int | None = None
    excluded: set[Point] = field(default_factory=set)


def reserved_settlements(game: 'GameState', owner: int, *, excluding_unit: int | None = None) -> frozenset[Point]:
    return frozenset(unit.settler_mission.destination for unit in game.units
        if unit.owner == owner and unit.id != excluding_unit and unit.transported_by is None
        and unit.settler_mission is not None
        and unit.settler_mission.goal == 'build_city' and unit.settler_mission.destination is not None)


def plan_settler(game: 'GameState', unit: 'Unit') -> SettlerMission:
    from civ3_ai.settler_locations import settlement_scores
    from .unit_rules import UnitOrder
    if not game.scenario.rules.units[unit.prototype].orders & UnitOrder.BUILD_CITY:
        raise ValueError('Unit cannot found cities')
    old = unit.settler_mission
    excluded = set() if old is None else set(old.excluded)
    destination: Point | None = None
    if (unit.x, unit.y) not in excluded and not any(city.owner == unit.owner for city in game.cities) and not any(
            (city.x, city.y) == (unit.x, unit.y) for city in game.cities):
        destination = (unit.x, unit.y)
    else:
        scores = settlement_scores(game, game.players[unit.owner], (unit.x, unit.y),
            reserved=reserved_settlements(game, unit.owner, excluding_unit=unit.id), excluded=frozenset(excluded))
        destination = max(scores, key=lambda point: scores[point]) if scores else None
    mission = SettlerMission('join_city' if destination is None else 'build_city', destination,
                            None if old is None else old.escort, excluded)
    unit.settler_mission = mission
    return mission


def assign_escort_state(game: 'GameState', settler: 'Unit', escort: 'Unit') -> tuple['Unit', 'Unit']:
    from .unit_rules import UnitDomain
    mission = settler.settler_mission
    kind = game.scenario.rules.units[escort.prototype]
    if mission is None or settler.id == escort.id or settler.owner != escort.owner:
        raise ValueError('Escort requires a same-owner settler mission')
    if kind.domain != UnitDomain.LAND or kind.defense <= 0:
        raise ValueError('Escort must defend on land')
    if mission.escort is not None or escort.escorting is not None:
        raise ValueError('Unit already has an escort assignment')
    mission.escort = escort.id
    settler.settler_mission = mission
    escort.escorting = settler.id
    return settler, escort


def assign_escort(game: 'GameState', settler: 'Unit', escort: 'Unit') -> None:
    assign_escort_state(game, settler, escort)


def clear_unit_missions(game: 'GameState', unit: 'Unit') -> None:
    """Detach reciprocal references before removal or reassignment."""
    for other in game.units:
        if other.escorting == unit.id:
            other.escorting = None
        if other.settler_mission is not None and other.settler_mission.escort == unit.id:
            other.settler_mission.escort = None
    unit.settler_mission = None
    unit.escorting = None
    unit.defender_destination = None
    unit.goto_destination = None
    game.visibility[unit.owner].exploration_targets.pop(unit.id, None)
    if unit.exploring or unit.automating:
        unit.action = ''
