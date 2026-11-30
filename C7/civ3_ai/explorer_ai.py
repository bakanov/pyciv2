"""Frontier exploration planning, reservations, and incremental movement."""
from dataclasses import dataclass, replace
from random import Random

from openciv3.game_state import GameState
from strategy.grid import distance
from openciv3.hydrology import is_water, land_strip
from openciv3.naval_risk import SINKING_FLAGS, hazardous_waters, safe_sea_travel
from openciv3.pathfinding import EPSILON, UnitPath, find_path, movement_cost
from openciv3.unit_entry import resolve_entry
from openciv3.unit_movement import MoveResult, MoveStatus, apply_move_result, move_unit
from openciv3.unit_rules import UnitDomain, UnitPrototype
from openciv3.units import Unit
from openciv3.visibility import update_visibility
from openciv3.world import Tile


@dataclass(frozen=True)
class ExplorationPlan:
    path: UnitPath
    score: int


@dataclass(frozen=True)
class ExplorationStep:
    plan: ExplorationPlan | None
    movement: MoveResult | None = None
    unit: Unit | None = None
    game: GameState | None = None


def exploration_score(game: GameState, unit: Unit, tile: Tile) -> int | None:
    knowledge = game.visibility[unit.owner]
    point = (tile.x, tile.y)
    if any((city.x, city.y) == point for city in game.cities):
        return None
    targets = [game.world.tile_at(*target) for owner, target in knowledge.exploration_targets.items() if owner != unit.id]
    if any(target == tile for target in targets):
        return None
    unknown = sum((neighbor.x, neighbor.y) not in knowledge.known for neighbor in (tile, *game.world.neighbors(tile)))
    if not unknown:
        return None
    origin = game.world.tile_at(unit.x, unit.y)
    if origin is None:
        raise ValueError('Explorer is outside the map')
    score = unknown ** 2 - distance(game.world, origin, tile)
    cities = [game.world.tile_at(city.x, city.y) for city in game.cities if city.owner == unit.owner]
    if cities:
        score -= min(distance(game.world, city, tile) for city in cities if city is not None)
    if targets:
        score += min(distance(game.world, target, tile) for target in targets if target is not None)
    return score


def _safe_naval_route(game: GameState, unit: Unit, kind: UnitPrototype, path: UnitPath,
                      *, safe_sea: bool) -> bool:
    source = game.world.tile_at(unit.x, unit.y)
    assert source is not None
    remaining = unit.movement_remaining
    for point in path.steps:
        if remaining <= EPSILON:
            if hazardous_waters(kind, source, safe_sea=safe_sea):
                return False
            remaining = float(kind.movement)
        target = game.world.tile_at(*point)
        assert target is not None
        if land_strip(game.world, source, target) or not resolve_entry(game, unit, target, respect_fog=False).peaceful:
            return False
        remaining -= movement_cost(game, unit.owner, source, target, prototype=unit.prototype, respect_fog=False)
        source = target
    return not hazardous_waters(kind, source, safe_sea=safe_sea)


def plan_exploration(game: GameState, unit: Unit, *, reserve: bool = True) -> ExplorationPlan | None:
    knowledge = game.visibility[unit.owner]
    if reserve:
        knowledge.exploration_targets.pop(unit.id, None)
    kind = game.scenario.rules.units[unit.prototype]
    land = kind.domain == UnitDomain.LAND
    avoid_wreck = kind.domain == UnitDomain.SEA and bool(kind.abilities & SINKING_FLAGS) and not game.players[unit.owner].human
    safe_sea = avoid_wreck and safe_sea_travel(game, unit.owner)
    candidates: list[tuple[int, Tile]] = []
    for tile in game.world.tiles:
        if (tile.x, tile.y) not in knowledge.frontier or is_water(tile) == land:
            continue
        if avoid_wreck and hazardous_waters(kind, tile, safe_sea=safe_sea):
            continue
        score = exploration_score(game, unit, tile)
        if score is not None:
            candidates.append((score, tile))
    for score, tile in sorted(candidates, key=lambda item: item[0], reverse=True):
        path = find_path(game, unit, tile)
        if path.reachable and (not avoid_wreck or _safe_naval_route(game, unit, kind, path, safe_sea=safe_sea)):
            if reserve:
                knowledge.exploration_targets[unit.id] = path.destination
            return ExplorationPlan(path, score)
    if reserve and not land and (not avoid_wreck or not knowledge.frontier):
        knowledge.fully_explored_oceans = True
    return None


def advance_exploration_plan(game: GameState, unit: Unit, plan: ExplorationPlan, *, rng: Random | None) -> ExplorationStep:
    knowledge = game.visibility[unit.owner]
    kind = game.scenario.rules.units[unit.prototype]
    avoid_wreck = kind.domain == UnitDomain.SEA and bool(kind.abilities & SINKING_FLAGS) and not game.players[unit.owner].human
    safe_sea = avoid_wreck and safe_sea_travel(game, unit.owner)
    origin = game.world.tile_at(unit.x, unit.y)
    endangered = avoid_wreck and origin is not None and hazardous_waters(kind, origin, safe_sea=safe_sea)
    if (not any(other.id == unit.id for other in game.units) or (plan.path.destination in knowledge.known and not endangered)
            or (unit.x, unit.y) == plan.path.destination or not plan.path.steps):
        knowledge.exploration_targets.pop(unit.id, None)
        return ExplorationStep(None, game=game)
    destination = game.world.tile_at(*plan.path.steps[0])
    entering_risk = avoid_wreck and destination is not None and hazardous_waters(kind, destination, safe_sea=safe_sea)
    if entering_risk and not _safe_naval_route(game, unit, kind, plan.path, safe_sea=safe_sea):
        knowledge.exploration_targets.pop(unit.id, None)
        return ExplorationStep(None, game=game)
    result = move_unit(game, unit, destination, rng=rng)
    unit = apply_move_result(unit, plan.path.steps[0], result)
    unit_index = next((index for index, candidate in enumerate(game.units) if candidate.id == unit.id), None)
    if unit_index is not None:
        game.units[unit_index] = unit
    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules, game.ownership,
                                        game.visibility, only_owner=unit.owner)
    if result.status == MoveStatus.EXHAUSTED:
        return ExplorationStep(plan, result, unit, game)
    if (result.status != MoveStatus.MOVED or result.combat is not None or result.raid is not None
            or (plan.path.destination in knowledge.known and not entering_risk) or len(plan.path.steps) == 1):
        knowledge.exploration_targets.pop(unit.id, None)
        return ExplorationStep(None, result, unit, game)
    return ExplorationStep(replace(plan, path=replace(plan.path, steps=plan.path.steps[1:])), result, unit, game)
