"""Offensive target scoring and incremental combat-plan execution.

Candidates are restricted to known hostile occupations or known camps. Fleets
target ships in sight. Target scores combine city and friendly-territory
bonuses with squared travel distance. Map order breaks ties. Plans retain
their paths until targets disappear, routes block, or combat changes the state.
"""
from dataclasses import dataclass, replace
from random import Random

from .movement import repair_path, safe_naval_route
from openciv3.combat_strength import top_defender
from openciv3.game_state import GameState
from strategy.grid_geometry import distance
from openciv3.world_grid import ring
from openciv3.hydrology import is_water
from openciv3.naval_risk import SINKING_FLAGS, safe_sea_travel
from openciv3.pathfinding import UnitPath, find_path, find_paths
from openciv3.unit_entry import resolve_entry
from openciv3.unit_movement import MoveResult, MoveStatus, move_unit_state
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitPrototype, UnitStrategy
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
        if resolve_entry(game, unit, camp).enterable:
            route = find_path(game, unit, camp)
            if route.reachable and route.steps:
                return CombatPlan(route, 0)
    return None


def _enemies(game: GameState, unit: Unit, tile: Tile) -> tuple[bool, bool]:
    point = (tile.x, tile.y)
    prototypes = game.scenario.rules.units
    if prototypes[unit.prototype].domain == UnitDomain.SEA:
        if not is_water(tile) or point not in game.visibility[unit.owner].visible:
            return False, False
        enemy_ship = any((other.x, other.y) == point and other.hit_points > 0 and other.transported_by is None
                         and prototypes[other.prototype].domain == UnitDomain.SEA
                         and game.diplomacy.at_war(unit.owner, other.owner) for other in game.units)
        return False, enemy_ship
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


def is_naval_combat_prototype(kind: UnitPrototype) -> bool:
    carriers = UnitStrategy.NAVAL_TRANSPORT | UnitStrategy.NAVAL_CARRIER | UnitStrategy.NAVAL_MISSILE_TRANSPORT
    supports_combat = not kind.strategies & carriers or bool(kind.strategies & UnitStrategy.NAVAL_POWER)
    return (kind.domain == UnitDomain.SEA and kind.attack > 0 and kind.movement > 0
            and not kind.abilities & UnitAbility.IMMOBILE and supports_combat)


def _can_attack_at_sea(game: GameState, unit: Unit) -> bool:
    return (is_naval_combat_prototype(game.scenario.rules.units[unit.prototype])
            and not any(other.transported_by == unit.id for other in game.units))


def plan_combat(game: GameState, unit: Unit, *, max_distance: int | None = None,
                target_points: frozenset[tuple[int, int]] | None = None) -> CombatPlan | None:
    origin = game.world.tile_at(unit.x, unit.y)
    if origin is None:
        raise ValueError('Attacker is outside the map')
    kind = game.scenario.rules.units[unit.prototype]
    naval = kind.domain == UnitDomain.SEA
    if naval and not _can_attack_at_sea(game, unit):
        return None
    target_range = 4 if max_distance is None and unit.owner == 0 else max_distance
    knowledge = game.visibility[unit.owner]
    known = knowledge.visible if naval else knowledge.known
    # Only occupied hostile tiles can score. Walk them in map order to retain
    # the same target for tied scores without scanning every known map tile.
    hostile_owners = {player.civilization for player in game.players
                      if game.diplomacy.at_war(unit.owner, player.civilization)}
    occupied = {(city.x, city.y) for city in game.cities if city.owner in hostile_owners}
    occupied.update((other.x, other.y) for other in game.units if other.owner in hostile_owners)
    if target_points is not None:
        allowed: frozenset[tuple[int, int]] = target_points
        occupied.intersection_update(allowed)
    candidates: list[tuple[float, Tile]] = []
    for x, y in sorted(occupied & known, key=lambda point: (point[1], point[0])):
        tile = game.world.tile_at(x, y)
        if tile is None:
            continue
        if target_range is not None and distance(game.world, origin, tile) > target_range:
            continue
        score = score_target(game, unit, tile)
        if score is not None:
            candidates.append((score, tile))
    # Stable map-order ties replace the legacy hash-set iteration order.
    candidates = sorted(candidates, key=lambda candidate: candidate[0], reverse=True)
    paths = find_paths(game, unit, [tile for _, tile in candidates])
    avoid_wreck = naval and bool(kind.abilities & SINKING_FLAGS)
    safe_sea = avoid_wreck and safe_sea_travel(game, unit.owner)
    for (score, _), path in zip(candidates, paths):
        if (path.reachable and path.steps and (max_distance is None or len(path.steps) <= max_distance)
                and (not avoid_wreck or safe_naval_route(
                    game, unit, kind, path, safe_sea=safe_sea, attack_destination=True))):
            return CombatPlan(path, score)
    return None


def advance_combat_plan(game: GameState, unit: Unit, plan: CombatPlan, *, rng: Random) -> CombatStep:
    _, step = advance_combat_plan_state(game, unit, plan, rng=rng)
    return step


def advance_combat_plan_state(
    game: GameState, unit: Unit, plan: CombatPlan, *, rng: Random,
    target_points: frozenset[tuple[int, int]] | None = None,
) -> tuple[GameState, CombatStep]:
    """Execute one step; retain exhausted plans, retire stale or blocked plans.

    The controller can call again while movement remains. Combat cancels the old
    route, allowing a fresh plan to account for casualties and changed targets.
    """
    if not any(other.id == unit.id for other in game.units):
        return game, CombatStep(None)
    target = game.world.tile_at(*plan.path.destination)
    origin = game.world.tile_at(unit.x, unit.y)
    if target is None or origin is None or origin == target:
        return game, CombatStep(None)
    if (target_points is not None and plan.path.destination not in target_points
            and not _known_camp(game, unit.owner, target)):
        return game, CombatStep(None)
    kind = game.scenario.rules.units[unit.prototype]
    naval = kind.domain == UnitDomain.SEA
    if naval and not _can_attack_at_sea(game, unit):
        return game, CombatStep(None)
    if not any(_enemies(game, unit, target)) and not _known_camp(game, unit.owner, target):
        return game, CombatStep(None)
    if len(plan.path.steps) > 1 and any(any(_enemies(game, unit, neighbor))
            or _known_camp(game, unit.owner, neighbor) for neighbor in game.world.neighbors(origin)):
        replacement = plan_combat(game, unit, target_points=target_points)
        if replacement is not None and replacement.path.destination != plan.path.destination:
            plan = replacement
    path = repair_path(game, unit, plan.path)
    if path is None:
        return game, CombatStep(None)
    if naval and kind.abilities & SINKING_FLAGS and not safe_naval_route(
            game, unit, kind, path, safe_sea=safe_sea_travel(game, unit.owner), attack_destination=True):
        return game, CombatStep(None)
    point = path.steps[0]
    game, unit, result = move_unit_state(game, unit, game.world.tile_at(*point), rng=rng)
    if result.status == MoveStatus.EXHAUSTED:
        return game, CombatStep(replace(plan, path=path), result, unit)
    if result.status != MoveStatus.MOVED or result.combat is not None or result.raid is not None:
        return game, CombatStep(None, result, unit)
    steps = path.steps[1:]
    return game, CombatStep(replace(plan, path=replace(path, steps=steps)) if steps else None, result, unit)
