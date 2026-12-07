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
from openciv3.city_growth import can_join_city, join_city_state
from openciv3.unit_entry import EntryIntent, can_escort_settler, resolve_entry
from openciv3.game_state import GameState
from openciv3.pathfinding import EPSILON, UnitPath, find_path, find_paths
from openciv3.unit_lifecycle import remove_unit_state
from openciv3.unit_missions import assign_escort_state, clear_unit_missions_state, plan_settler
from openciv3.unit_movement import MoveResult, MoveStatus, follow_path_state, move_unit_state
from openciv3.units import Unit
from .movement import repair_path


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


def _retarget(game: GameState, settler: Unit, movement: MoveResult | None = None) -> SettlerStep:
    mission = settler.settler_mission
    assert mission is not None
    if mission.destination is not None:
        mission.excluded.add(mission.destination)
    settler.settler_mission = mission
    settler.settler_mission = plan_settler(game, settler)
    settler.movement_remaining = 0.0
    return SettlerStep(SettlerStatus.RETARGETED, movement, game=game, settler=settler)


def _found_settlement(game: GameState, settler: Unit, rng: Random, recovery: bool) -> SettlerStep:
    if not can_found_city(game, settler):
        return _retarget(game, settler)
    game, city = found_city_state(game, settler, next_city_name(game, settler.owner), rng=rng, recovery=recovery)
    return SettlerStep(SettlerStatus.FOUNDED, city=city.id, game=game, settler=settler)


def _advance_on_route(game: GameState, settler: Unit, path: UnitPath, rng: Random) -> SettlerStep:
    mission = settler.settler_mission
    assert mission is not None
    game, settler, movement = move_unit_state(game, settler, game.world.tile_at(*path.steps[0]), rng=rng)
    if movement.status == MoveStatus.MOVED:
        mission.remaining_steps = path.steps[1:]
        settler.settler_mission = mission
        return SettlerStep(SettlerStatus.MOVED, movement, game=game, settler=settler)
    if movement.status == MoveStatus.KILLED:
        return SettlerStep(SettlerStatus.REMOVED, movement, game=game, settler=settler)
    return _retarget(game, settler, movement)


def advance_settler(game: GameState, settler: Unit, *, rng: Random, recovery: bool = False) -> SettlerStep:
    if not any(unit.id == settler.id for unit in game.units):
        return SettlerStep(SettlerStatus.REMOVED, settler=settler)
    if settler.movement_remaining <= EPSILON:
        return SettlerStep(SettlerStatus.WAITING, settler=settler)
    mission = settler.settler_mission or plan_settler(game, settler)
    settler.settler_mission = mission
    if recovery and mission.escort is not None:
        settler.movement_remaining = 0.0
        return SettlerStep(SettlerStatus.WAITING, settler=settler)
    if mission.goal == 'join_city':
        cities = {(city.x, city.y): city for city in game.cities if can_join_city(game, settler, city)}
        join_tiles = [tile for point in cities if (tile := game.world.tile_at(*point)) is not None]
        routes = find_paths(game, settler, join_tiles)
        route = min((path for path in routes if path.reachable),
                    key=lambda path: (path.cost, len(path.steps), cities[path.destination].id), default=None)
        if route is not None:
            city = cities[route.destination]
            if not route.steps:
                game, city = join_city_state(game, settler, city)
                return SettlerStep(SettlerStatus.REMOVED, city=city.id, game=game, settler=settler)
            mission.destination = route.destination
            settler.settler_mission = mission
            game, settler, movement = move_unit_state(game, settler, game.world.tile_at(*route.steps[0]), rng=rng)
            if movement.status == MoveStatus.MOVED:
                return SettlerStep(SettlerStatus.MOVED, movement, game=game, settler=settler)
            if movement.status == MoveStatus.KILLED:
                return SettlerStep(SettlerStatus.REMOVED, movement, game=game, settler=settler)
            settler.movement_remaining = 0.0
            return SettlerStep(SettlerStatus.WAITING, movement, game=game, settler=settler)
        game, _ = remove_unit_state(game, settler)
        return SettlerStep(SettlerStatus.REMOVED, game=game, settler=settler)
    target = game.world.tile_at(*mission.destination) if mission.destination is not None else None
    centers = {(city.x, city.y) for city in game.cities}
    if target is None or (target.x, target.y) in centers or any((tile.x, tile.y) in centers for tile in game.world.neighbors(target)):
        game, settler = clear_unit_missions_state(game, settler)
        return SettlerStep(SettlerStatus.REPLAN, game=game, settler=settler)
    if (settler.x, settler.y) == mission.destination:
        return _found_settlement(game, settler, rng, recovery)
    if mission.escort is None:
        settler.movement_remaining = 0.0
        return SettlerStep(SettlerStatus.WAITING, settler=settler)
    escort = next((unit for unit in game.units if unit.id == mission.escort), None)
    if escort is None or not can_escort_settler(game, escort):
        game, settler = clear_unit_missions_state(game, settler)
        return SettlerStep(SettlerStatus.REPLAN, game=game, settler=settler)
    previous_path = UnitPath((target.x, target.y), mission.remaining_steps, bool(mission.remaining_steps))
    path = repair_path(game, settler, previous_path)
    if path is None:
        return _retarget(game, settler)
    return _advance_on_route(game, settler, path, rng)


def recruit_escort(game: GameState, escort: Unit) -> Unit | None:
    _, settler = recruit_escort_state(game, escort)
    return settler


def recruit_escort_state(game: GameState, escort: Unit) -> tuple[Unit, Unit | None]:
    if escort.escorting is not None or not can_escort_settler(game, escort):
        return escort, None
    for settler in game.units:
        if (settler.id != escort.id and settler.owner == escort.owner and (settler.x, settler.y) == (escort.x, escort.y)
                and settler.transported_by is None and settler.settler_mission is not None
                and settler.settler_mission.goal == 'build_city' and settler.settler_mission.escort is None):
            settler, escort = assign_escort_state(game, settler, escort)
            return escort, settler
    return escort, None


def play_escort_state(game: GameState, escort: Unit, *, rng: Random,
                      recovery: bool = False) -> tuple[GameState, Unit, Unit, tuple[MoveResult, ...]]:
    """Move the settler first, then catch up and consume remaining escort movement."""
    settler = next((unit for unit in game.units if unit.id == escort.escorting), None)
    if settler is None or settler.settler_mission is None:
        escort.escorting = None
        return game, escort, escort, ()
    moves: list[MoveResult] = []
    if recovery:
        return _play_protected_escort(game, escort, settler, rng)
    while settler.movement_remaining > EPSILON and settler.transported_by is None:
        before = (settler.x, settler.y, settler.movement_remaining)
        result = advance_settler(game, settler, rng=rng, recovery=recovery)
        if result.game is not None:
            game = result.game
        if result.settler is not None:
            settler = result.settler
        if result.movement is not None:
            moves.append(result.movement)
        if result.status in (SettlerStatus.FOUNDED, SettlerStatus.REMOVED, SettlerStatus.REPLAN):
            escort = next((unit for unit in game.units if unit.id == escort.id), escort)
            return game, escort, settler, tuple(moves)
        if result.status != SettlerStatus.MOVED:
            break
        if before == (settler.x, settler.y, settler.movement_remaining):
            settler.movement_remaining = 0.0
            break
    if escort.escorting != settler.id:
        return game, escort, settler, tuple(moves)
    return _escort_catches_up(game, escort, settler, rng, moves)


def _escort_catches_up(game: GameState, escort: Unit, settler: Unit, rng: Random,
                       moves: list[MoveResult]) -> tuple[GameState, Unit, Unit, tuple[MoveResult, ...]]:
    if (escort.x, escort.y) == (settler.x, settler.y):
        escort.movement_remaining = 0.0
        return game, escort, settler, tuple(moves)
    tile = game.world.tile_at(settler.x, settler.y)
    assert tile is not None
    path = find_path(game, escort, tile)
    game, escort, progress = follow_path_state(game, escort, path, rng=rng)
    moves.extend(progress.moves)
    if (escort.x, escort.y) == (settler.x, settler.y):
        escort.movement_remaining = 0.0
    stopped = progress.stopped
    if stopped is not None and stopped not in progress.moves:
        moves.append(stopped)
    return game, escort, settler, tuple(moves)


def _play_protected_escort(game: GameState, escort: Unit, settler: Unit, rng: Random
                          ) -> tuple[GameState, Unit, Unit, tuple[MoveResult, ...]]:
    if not can_escort_settler(game, escort):
        game, settler = clear_unit_missions_state(game, settler)
        return game, escort, settler, ()
    moves: list[MoveResult] = []
    if (escort.x, escort.y) != (settler.x, settler.y):
        return _escort_catches_up(game, escort, settler, rng, moves)
    while settler.movement_remaining > EPSILON and settler.transported_by is None:
        mission = settler.settler_mission
        if mission is None or mission.destination is None:
            game, settler = clear_unit_missions_state(game, settler)
            break
        if (settler.x, settler.y) == mission.destination:
            founded = _found_settlement(game, settler, rng, True)
            assert founded.game is not None and founded.settler is not None
            escort = next((unit for unit in founded.game.units if unit.id == escort.id), escort)
            return founded.game, escort, founded.settler, tuple(moves)
        if escort.movement_remaining <= EPSILON:
            break
        path = repair_path(game, settler, UnitPath(mission.destination, mission.remaining_steps, bool(mission.remaining_steps)))
        tile = game.world.tile_at(*path.steps[0]) if path is not None and path.steps else None
        if path is None or tile is None or resolve_entry(game, escort, tile, respect_fog=True) != EntryIntent.MOVE_FREELY:
            _retarget(game, settler)
            break
        if resolve_entry(game, settler, tile, respect_fog=True) != EntryIntent.MOVE_FREELY:
            _retarget(game, settler)
            break
        game, escort, escort_step = move_unit_state(game, escort, tile, rng=rng)
        moves.append(escort_step)
        if escort_step.status != MoveStatus.MOVED:
            break
        step = _advance_on_route(game, settler, path, rng)
        assert step.game is not None and step.settler is not None
        game, settler = step.game, step.settler
        if step.movement is not None:
            moves.append(step.movement)
        if step.status != SettlerStatus.MOVED:
            break
    if escort.escorting != settler.id:
        escort = next((unit for unit in game.units if unit.id == escort.id), escort)
    return game, escort, settler, tuple(moves)


def play_escort(game: GameState, escort: Unit, *, rng: Random) -> tuple[MoveResult, ...]:
    _, _, _, moves = play_escort_state(game, escort, rng=rng)
    return moves
