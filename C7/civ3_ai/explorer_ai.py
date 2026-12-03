"""Frontier exploration planning, reservations, and incremental movement."""
from dataclasses import dataclass, replace
from random import Random

from .movement import repair_path, safe_naval_route
from openciv3.game_state import GameState
from strategy.grid_geometry import distance
from openciv3.hydrology import is_water
from openciv3.naval_risk import SINKING_FLAGS, hazardous_waters, safe_sea_travel
from openciv3.pathfinding import UnitPath, find_paths
from openciv3.unit_movement import MoveResult, MoveStatus, move_unit_state
from openciv3.unit_rules import UnitDomain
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


def clear_exploration_target(game: GameState, unit: Unit) -> GameState:
    knowledge = game.visibility[unit.owner]
    if unit.id in knowledge.exploration_targets:
        knowledge.exploration_targets.pop(unit.id)
        game.visibility[unit.owner] = knowledge
    return game


def plan_exploration(game: GameState, unit: Unit, *, reserve: bool = True) -> ExplorationPlan | None:
    _, plan = plan_exploration_state(game, unit, reserve=reserve)
    return plan


def plan_exploration_state(
    game: GameState, unit: Unit, *, reserve: bool = True,
) -> tuple[GameState, ExplorationPlan | None]:
    if reserve:
        game = clear_exploration_target(game, unit)
    knowledge = game.visibility[unit.owner]
    kind = game.scenario.rules.units[unit.prototype]
    land = kind.domain == UnitDomain.LAND
    avoid_wreck = (kind.domain == UnitDomain.SEA and bool(kind.abilities & SINKING_FLAGS)
                   and not game.is_human_controlled(game.players[unit.owner]))
    safe_sea = avoid_wreck and safe_sea_travel(game, unit.owner)
    candidates: list[tuple[int, Tile]] = []
    # Keep map order for equal scores without visiting tiles outside the frontier.
    for x, y in sorted(knowledge.frontier, key=lambda point: (point[1], point[0])):
        tile = game.world.tile_at(x, y)
        if tile is None or is_water(tile) == land:
            continue
        if avoid_wreck and hazardous_waters(kind, tile, safe_sea=safe_sea):
            continue
        score = exploration_score(game, unit, tile)
        if score is not None:
            candidates.append((score, tile))
    candidates = sorted(candidates, key=lambda item: item[0], reverse=True)
    paths = find_paths(game, unit, [tile for _, tile in candidates])
    for (score, _), path in zip(candidates, paths):
        if path.reachable and (not avoid_wreck or safe_naval_route(game, unit, kind, path, safe_sea=safe_sea)):
            if reserve:
                knowledge.exploration_targets[unit.id] = path.destination
                game.visibility[unit.owner] = knowledge
            return game, ExplorationPlan(path, score)
    if reserve and not land and (not avoid_wreck or not knowledge.frontier):
        knowledge.fully_explored_oceans = True
        game.visibility[unit.owner] = knowledge
    return game, None


def advance_exploration_plan(game: GameState, unit: Unit, plan: ExplorationPlan, *, rng: Random | None) -> ExplorationStep:
    knowledge = game.visibility[unit.owner]
    kind = game.scenario.rules.units[unit.prototype]
    avoid_wreck = (kind.domain == UnitDomain.SEA and bool(kind.abilities & SINKING_FLAGS)
                   and not game.is_human_controlled(game.players[unit.owner]))
    safe_sea = avoid_wreck and safe_sea_travel(game, unit.owner)
    origin = game.world.tile_at(unit.x, unit.y)
    endangered = avoid_wreck and origin is not None and hazardous_waters(kind, origin, safe_sea=safe_sea)
    if (not any(other.id == unit.id for other in game.units) or (plan.path.destination in knowledge.known and not endangered)
            or (unit.x, unit.y) == plan.path.destination):
        return ExplorationStep(None, game=clear_exploration_target(game, unit))
    path = repair_path(game, unit, plan.path)
    if path is None:
        return ExplorationStep(None, game=clear_exploration_target(game, unit))
    point = path.steps[0]
    destination = game.world.tile_at(*point)
    entering_risk = avoid_wreck and destination is not None and hazardous_waters(kind, destination, safe_sea=safe_sea)
    if entering_risk and not safe_naval_route(game, unit, kind, path, safe_sea=safe_sea):
        return ExplorationStep(None, game=clear_exploration_target(game, unit))
    game, unit, result = move_unit_state(game, unit, destination, rng=rng)
    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules, game.ownership,
                                        game.visibility, only_owner=unit.owner)
    knowledge = game.visibility[unit.owner]
    if result.status == MoveStatus.EXHAUSTED:
        return ExplorationStep(replace(plan, path=path), result, unit, game)
    if (result.status != MoveStatus.MOVED or result.combat is not None or result.raid is not None
            or (path.destination in knowledge.known and not entering_risk) or len(path.steps) == 1):
        return ExplorationStep(None, result, unit, clear_exploration_target(game, unit))
    return ExplorationStep(replace(plan, path=replace(path, steps=path.steps[1:])), result, unit, game)
