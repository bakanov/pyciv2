"""Execute settlement, population-transfer, and escort missions.

A mission can move, wait, retarget, request replanning, found a city, join an
existing city, or report removal. Site scoring lives in settler_locations;
this module only advances persistent intent through legal movement and city
commands, so blocked destinations cannot bypass ordinary entry rules.
"""
from dataclasses import dataclass
from enum import Enum
from random import Random

from openciv3.city_founding import can_found_city, found_city_state
from openciv3.city_names import next_city_name
from openciv3.city_growth import can_join_city, join_city
from openciv3.unit_entry import can_defend_on_land
from openciv3.game_state import GameState
from openciv3.pathfinding import EPSILON, find_path
from openciv3.unit_lifecycle import remove_unit
from openciv3.unit_missions import assign_escort, clear_unit_missions, plan_settler
from openciv3.unit_movement import MoveResult, MoveStatus, apply_move_result, follow_path, move_unit
from openciv3.units import Unit


def _move_settler(game: GameState, settler: Unit, point: tuple[int, int], rng: Random) -> tuple[Unit, MoveResult]:
    movement = move_unit(game, settler, game.world.tile_at(*point), rng=rng)
    if movement.status == MoveStatus.MOVED:
        settler.previous_x, settler.previous_y = settler.x, settler.y
        settler.x, settler.y = point
        settler.movement_remaining = max(0.0, settler.movement_remaining - movement.cost)
    return settler, movement


class SettlerStatus(Enum):
    MOVED = 'moved'
    WAITING = 'waiting'
    RETARGETED = 'retargeted'
    REPLAN = 'replan'
    FOUNDED = 'founded'
    REMOVED = 'removed'


@dataclass(frozen=True)
class SettlerStep:
    status: SettlerStatus
    movement: MoveResult | None = None
    city: int | None = None
    game: GameState | None = None
    settler: Unit | None = None


def _retarget(game: GameState, settler: Unit) -> SettlerStep:
    mission = settler.settler_mission
    assert mission is not None
    if mission.destination is not None:
        mission.excluded.add(mission.destination)
    plan_settler(game, settler)
    settler.movement_remaining = 0.0
    return SettlerStep(SettlerStatus.RETARGETED, settler=settler)


def advance_settler(game: GameState, settler: Unit, *, rng: Random) -> SettlerStep:
    if not any(unit.id == settler.id for unit in game.units):
        return SettlerStep(SettlerStatus.REMOVED, settler=settler)
    if settler.movement_remaining <= EPSILON:
        return SettlerStep(SettlerStatus.WAITING, settler=settler)
    mission = settler.settler_mission or plan_settler(game, settler)
    if mission.goal == 'join_city':
        routes = []
        for city in game.cities:
            if not can_join_city(game, settler, city):
                continue
            center = game.world.tile_at(city.x, city.y)
            if center is None:
                continue
            route = find_path(game, settler, center)
            if route.reachable:
                routes.append((route, city))
        if routes:
            route, city = min(routes, key=lambda item: (item[0].cost, len(item[0].steps), item[1].id))
            if not route.steps:
                join_city(game, settler, city)
                return SettlerStep(SettlerStatus.REMOVED, city=city.id, settler=settler)
            mission.destination = route.destination
            settler, movement = _move_settler(game, settler, route.steps[0], rng)
            if movement.status == MoveStatus.MOVED:
                return SettlerStep(SettlerStatus.MOVED, movement, settler=settler)
            if movement.status == MoveStatus.KILLED:
                return SettlerStep(SettlerStatus.REMOVED, movement, settler=settler)
            settler.movement_remaining = 0.0
            return SettlerStep(SettlerStatus.WAITING, movement, settler=settler)
        remove_unit(game, settler)
        return SettlerStep(SettlerStatus.REMOVED, settler=settler)
    target = game.world.tile_at(*mission.destination) if mission.destination is not None else None
    centers = {(city.x, city.y) for city in game.cities}
    if target is None or (target.x, target.y) in centers or any((tile.x, tile.y) in centers for tile in game.world.neighbors(target)):
        clear_unit_missions(game, settler)
        return SettlerStep(SettlerStatus.REPLAN, settler=settler)
    if (settler.x, settler.y) == mission.destination:
        if not can_found_city(game, settler):
            return _retarget(game, settler)
        game, city = found_city_state(game, settler, next_city_name(game, settler.owner), rng=rng)
        return SettlerStep(SettlerStatus.FOUNDED, city=city.id, game=game, settler=settler)
    if mission.escort is None:
        settler.movement_remaining = 0.0
        return SettlerStep(SettlerStatus.WAITING, settler=settler)
    path = find_path(game, settler, target)
    if not path.reachable or not path.steps:
        return _retarget(game, settler)
    settler, movement = _move_settler(game, settler, path.steps[0], rng)
    if movement.status == MoveStatus.MOVED:
        return SettlerStep(SettlerStatus.MOVED, movement, settler=settler)
    if movement.status == MoveStatus.KILLED:
        return SettlerStep(SettlerStatus.REMOVED, movement, settler=settler)
    return _retarget(game, settler)


def recruit_escort(game: GameState, escort: Unit) -> Unit | None:
    if escort.escorting is not None or not can_defend_on_land(game, escort):
        return None
    for settler in game.units:
        if (settler.id != escort.id and settler.owner == escort.owner and (settler.x, settler.y) == (escort.x, escort.y)
                and settler.transported_by is None and settler.settler_mission is not None
                and settler.settler_mission.goal == 'build_city' and settler.settler_mission.escort is None):
            assign_escort(game, settler, escort)
            return settler
    return None


def play_escort_state(game: GameState, escort: Unit, *, rng: Random) -> tuple[GameState, Unit, Unit, tuple[MoveResult, ...]]:
    """Move the settler first, then catch up and consume remaining escort movement."""
    settler = next((unit for unit in game.units if unit.id == escort.escorting), None)
    if settler is None or settler.settler_mission is None:
        escort.escorting = None
        return game, escort, escort, ()
    while settler.movement_remaining > EPSILON and settler.transported_by is None:
        before = (settler.x, settler.y, settler.movement_remaining)
        result = advance_settler(game, settler, rng=rng)
        if result.game is not None:
            game = result.game
        if result.settler is not None:
            settler = result.settler
        if result.status in (SettlerStatus.FOUNDED, SettlerStatus.REMOVED, SettlerStatus.REPLAN):
            return game, escort, settler, ()
        if result.status != SettlerStatus.MOVED:
            break
        if before == (settler.x, settler.y, settler.movement_remaining):
            settler.movement_remaining = 0.0
            return game, escort, settler, ()
    if (escort.x, escort.y) == (settler.x, settler.y):
        escort.movement_remaining = 0.0
        return game, escort, settler, ()
    tile = game.world.tile_at(settler.x, settler.y)
    assert tile is not None
    path = find_path(game, escort, tile)
    progress = follow_path(game, escort, path, rng=rng)
    for index, movement in enumerate(progress.moves):
        escort = apply_move_result(escort, path.steps[index], movement)
    if (escort.x, escort.y) == (settler.x, settler.y):
        escort.movement_remaining = 0.0
    stopped = progress.stopped
    if stopped is not None and stopped not in progress.moves:
        return game, escort, settler, progress.moves + (stopped,)
    return game, escort, settler, progress.moves


def play_escort(game: GameState, escort: Unit, *, rng: Random) -> tuple[MoveResult, ...]:
    _, _, _, moves = play_escort_state(game, escort, rng=rng)
    return moves
