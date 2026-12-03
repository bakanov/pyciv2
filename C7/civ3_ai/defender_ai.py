"""Assign defenders to at-risk cities and execute their routes."""
from dataclasses import dataclass, replace
from random import Random

from .movement import repair_path
from openciv3.game_state import GameState
from strategy.grid_geometry import distance
from openciv3.pathfinding import UnitPath, find_path
from openciv3.unit_movement import MoveResult, MoveStatus, apply_move_result, move_unit
from openciv3.unit_entry import can_defend_on_land
from openciv3.unit_turns import fortify_on_map_state
from openciv3.units import Unit


@dataclass(frozen=True)
class DefensePlan:
    path: UnitPath
    city: int | None = None


@dataclass(frozen=True)
class DefenseStep:
    plan: DefensePlan | None
    movement: MoveResult | None = None
    unit: Unit | None = None
    game: GameState | None = None


def defense_scores(game: GameState, unit: Unit, min_defenders: int) -> dict[int, int]:
    if min_defenders < 0:
        raise ValueError('Minimum defenders must be nonnegative')
    origin = game.world.tile_at(unit.x, unit.y)
    if origin is None:
        raise ValueError('Defender is outside the map')
    scores: dict[int, int] = {}
    for city in game.cities:
        if city.owner != unit.owner:
            continue
        target = game.world.tile_at(city.x, city.y)
        assert target is not None
        count = sum(other.owner == city.owner and (other.x, other.y) == (city.x, city.y)
                    and can_defend_on_land(game, other) for other in game.units)
        assigned = sum(other.owner == unit.owner and other.defender_destination == (city.x, city.y) for other in game.units)
        scores[city.id] = (10 if count < min_defenders else 0) - distance(game.world, origin, target) - 3 * assigned
    return scores


def defend_in_place(unit: Unit) -> DefensePlan:
    point = (unit.x, unit.y)
    unit.defender_destination = point
    return DefensePlan(UnitPath(point, (), True))


def plan_city_defense(game: GameState, unit: Unit, min_defenders: int = 1) -> DefensePlan | None:
    if not can_defend_on_land(game, unit):
        return defend_in_place(unit)
    scores = defense_scores(game, unit, min_defenders)
    cities = {city.id: city for city in game.cities if city.owner == unit.owner}
    for selected in sorted(scores, key=lambda selected: scores[selected], reverse=True):
        # The legacy caller uses Int32.MaxValue to force a defensive assignment.
        if scores[selected] <= 0 and min_defenders != 2**31 - 1:
            break
        city = cities[selected]
        tile = game.world.tile_at(city.x, city.y)
        assert tile is not None
        path = find_path(game, unit, tile)
        if path.reachable:
            unit.defender_destination = path.destination
            return DefensePlan(path, city.id)
    unit.defender_destination = None
    return None


def advance_defense_plan(game: GameState, unit: Unit, plan: DefensePlan, *, rng: Random) -> DefenseStep:
    """Fortify at the destination; cancel routes to cities lost or destroyed."""
    if not any(other.id == unit.id for other in game.units) or (plan.city is not None and not any(
            city.id == plan.city and city.owner == unit.owner and (city.x, city.y) == plan.path.destination
            for city in game.cities)):
        unit.defender_destination = None
        return DefenseStep(None, unit=unit)
    if (unit.x, unit.y) == plan.path.destination:
        game, unit = fortify_on_map_state(game, unit)
        return DefenseStep(None, unit=unit, game=game)
    path = repair_path(game, unit, plan.path)
    if path is None:
        unit.defender_destination = None
        return DefenseStep(None, unit=unit)
    point = path.steps[0]
    result = move_unit(game, unit, game.world.tile_at(*point), rng=rng)
    unit = apply_move_result(unit, point, result)
    if result.status == MoveStatus.EXHAUSTED:
        return DefenseStep(replace(plan, path=path), result, unit)
    if result.status != MoveStatus.MOVED or result.combat is not None or result.raid is not None:
        unit.defender_destination = None
        return DefenseStep(None, result, unit)
    remaining = replace(plan, path=replace(path, steps=path.steps[1:]))
    # Fortification happens on the next action, matching legacy turn-loop timing.
    return DefenseStep(remaining, result, unit)
