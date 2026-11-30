"""Offensive target scoring and incremental combat-plan execution.

Candidates are restricted to known hostile occupations or known camps. City and
friendly-territory bonuses compete against squared travel distance; stable map
order breaks ties. Plans retain their remaining path across movement steps and
are cancelled when targets disappear, routes block, or combat changes the state.
"""
from dataclasses import dataclass, replace
from random import Random

from openciv3.combat_strength import top_defender
from openciv3.game_state import GameState
from strategy.grid import distance, ring
from openciv3.hydrology import is_water
from openciv3.pathfinding import UnitPath, find_path
from openciv3.unit_entry import resolve_entry
from openciv3.unit_movement import MoveResult, MoveStatus, apply_move_result, move_unit
from openciv3.unit_rules import UnitDomain
from openciv3.units import Unit
from openciv3.world import Overlay, Tile


@dataclass(frozen=True)
class CombatPlan:
    path: UnitPath
    score: float


@dataclass(frozen=True)
class CombatStep:
    plan: CombatPlan | None
    movement: MoveResult | None = None
    unit: Unit | None = None


def _known_camp(game: GameState, owner: int, tile: Tile) -> bool:
    knowledge = game.visibility[owner]
    point = (tile.x, tile.y)
    overlays = tile.overlays if point in knowledge.visible else knowledge.known_overlays.get(point, Overlay(0))
    return bool(overlays & Overlay.BARBARIAN_CAMP)


def plan_camp_attack(game: GameState, unit: Unit) -> CombatPlan | None:
    if game.scenario.rules.units[unit.prototype].attack <= 0:
        return None
    origin = game.world.tile_at(unit.x, unit.y)
    if origin is None:
        raise ValueError('Attacker is outside the map')
    nearby = {tile for radius in range(1, 4) for tile in ring(game.world, origin, radius)}
    camps = sorted((tile for tile in nearby if (tile.x, tile.y) != (origin.x, origin.y) and _known_camp(game, unit.owner, tile)),
                   key=lambda tile: (distance(game.world, origin, tile), tile.y, tile.x))
    for camp in camps:
        if resolve_entry(game, unit, camp).forceable:
            route = find_path(game, unit, camp)
            if route.reachable and route.steps:
                return CombatPlan(route, 0)
    return None


def _enemies(game: GameState, unit: Unit, tile: Tile) -> tuple[bool, bool]:
    point = (tile.x, tile.y)
    city = any((city.x, city.y) == point and game.diplomacy.at_war(unit.owner, city.owner)
               for city in game.cities)
    # Check all occupants, so a friendly first unit cannot conceal a hostile stack.
    units = any((other.x, other.y) == point and game.diplomacy.at_war(unit.owner, other.owner)
                for other in game.units)
    return city, units


def score_target(game: GameState, unit: Unit, tile: Tile) -> float | None:
    enemy_city, enemy_units = _enemies(game, unit, tile)
    if not enemy_city and not enemy_units:
        return None
    if (not is_water(tile)) != (game.scenario.rules.units[unit.prototype].domain == UnitDomain.LAND):
        return None
    origin = game.world.tile_at(unit.x, unit.y)
    if origin is None:
        raise ValueError('Attacker is outside the map')
    score = 0.0
    if enemy_units and not enemy_city:
        defender = top_defender(game, unit, tile)
        if defender is None:
            return None
        attack = game.scenario.rules.units[defender.prototype].attack
        claim = game.ownership.get((tile.x, tile.y))
        if any(city.id == claim and city.owner == unit.owner for city in game.cities):
            score += 3 * attack
        for neighbor in game.world.neighbors(tile):
            if any((city.x, city.y) == (neighbor.x, neighbor.y) and city.owner == unit.owner for city in game.cities):
                score += 3 * attack
            if neighbor == origin:
                score += attack
    if enemy_city:
        score += 10 if enemy_units else 20
    return score - distance(game.world, origin, tile) ** 2


def plan_combat(game: GameState, unit: Unit) -> CombatPlan | None:
    origin = game.world.tile_at(unit.x, unit.y)
    if origin is None:
        raise ValueError('Attacker is outside the map')
    known = game.visibility[unit.owner].known
    # Only occupied hostile tiles can score. Walk them in map order to retain
    # the same target for tied scores without scanning every known map tile.
    hostile_owners = {player.civilization for player in game.players
                      if game.diplomacy.at_war(unit.owner, player.civilization)}
    occupied = {(city.x, city.y) for city in game.cities if city.owner in hostile_owners}
    occupied.update((other.x, other.y) for other in game.units if other.owner in hostile_owners)
    candidates: list[tuple[float, Tile]] = []
    for x, y in sorted(occupied & known, key=lambda point: (point[1], point[0])):
        tile = game.world.tile_at(x, y)
        if tile is None:
            continue
        if unit.owner == 0 and distance(game.world, origin, tile) > 4:
            continue
        score = score_target(game, unit, tile)
        if score is not None:
            candidates.append((score, tile))
    # Stable map-order ties replace the legacy hash-set iteration order.
    for score, tile in sorted(candidates, key=lambda candidate: candidate[0], reverse=True):
        path = find_path(game, unit, tile)
        if path.reachable:
            return CombatPlan(path, score)
    return None


def advance_combat_plan(game: GameState, unit: Unit, plan: CombatPlan, *, rng: Random) -> CombatStep:
    """Execute one step; retain exhausted plans, retire stale or blocked plans.

    The controller can call again while movement remains. Combat cancels the old
    route, allowing a fresh plan to account for casualties and changed targets.
    """
    if not any(other.id == unit.id for other in game.units):
        return CombatStep(None)
    target = game.world.tile_at(*plan.path.destination)
    origin = game.world.tile_at(unit.x, unit.y)
    if target is None or origin is None or origin == target or not plan.path.steps:
        return CombatStep(None)
    if not any(_enemies(game, unit, target)) and not _known_camp(game, unit.owner, target):
        return CombatStep(None)
    if len(plan.path.steps) > 1 and any(any(_enemies(game, unit, neighbor))
            or _known_camp(game, unit.owner, neighbor) for neighbor in game.world.neighbors(origin)):
        replacement = plan_combat(game, unit)
        if replacement is not None and replacement.path.destination != plan.path.destination:
            plan = replacement
    result = move_unit(game, unit, game.world.tile_at(*plan.path.steps[0]), rng=rng)
    unit = apply_move_result(unit, plan.path.steps[0], result)
    if result.status == MoveStatus.EXHAUSTED:
        return CombatStep(plan, result, unit)
    if result.status != MoveStatus.MOVED or result.combat is not None or result.raid is not None:
        return CombatStep(None, result, unit)
    steps = plan.path.steps[1:]
    return CombatStep(replace(plan, path=replace(plan.path, steps=steps)) if steps else None, result, unit)
