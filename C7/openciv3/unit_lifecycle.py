"""Stable-ID removal, civilization elimination, and the former Lua disband reward."""
from collections.abc import Sequence
from dataclasses import dataclass
from math import floor, isfinite

from .building_rules import BuildingEffect
from .game_state import CivilizationDefeat, GameState
from .hydrology import is_water
from .scenario_model import REGICIDE_MODES
from .treasure import is_treasure
from .unit_missions import clear_unit_missions
from .unit_rules import UnitAbility, UnitDomain, UnitOrder
from .units import Unit
from .visibility import update_visibility


@dataclass(frozen=True)
class RemovalResult:
    removed: tuple[int, ...]
    defeated: tuple[int, ...]
    shields: int = 0


def _king(game: GameState, unit: Unit) -> bool:
    return bool(game.scenario.rules.units[unit.prototype].abilities & UnitAbility.KING)


def _has_king(game: GameState, owner: int) -> bool:
    return any(unit.owner == owner and _king(game, unit) for unit in game.units)


def regicide_survival_after_removal(game: GameState, owner: int, removed: set[int]) -> bool | None:
    if not game.scenario.options.victory_flags & REGICIDE_MODES:
        return None
    kings = {unit.id for unit in game.units if unit.owner == owner and _king(game, unit)}
    return bool(kings - removed) if kings else None


def remove_unit(game: GameState, unit: Unit) -> RemovalResult:
    """Remove a unit and its cargo, then apply the existing elimination rule."""
    return remove_units(game, (unit,))


def remove_unit_state(game: GameState, unit: Unit) -> tuple[GameState, RemovalResult]:
    return remove_units_state(game, (unit,))


def remove_units(game: GameState, units: Sequence[Unit]) -> RemovalResult:
    game, result = remove_units_state(game, units)
    return result


def _mark_defeated(game: GameState, owner: int) -> None:
    game.civilization_defeats.append(CivilizationDefeat(owner, game.diplomacy.at_war(game.human_player, owner)))
    game.players[owner].defeated = True
    # Keep the defeated civilization's knowledge for the victory report.
    for player in game.players:
        player.contacts.discard(owner)
    game.diplomacy.relationships = {pair: relation for pair, relation in game.diplomacy.relationships.items()
                                   if owner not in pair}


def remove_units_state(game: GameState, units: Sequence[Unit]) -> tuple[GameState, RemovalResult]:
    """Remove a group and its cargo before checking elimination and visibility.

    Outside Regicide, a civilization survives with a populated city or a settler.
    """
    if not units:
        return game, RemovalResult((), ())
    live = {unit.id: unit for unit in game.units}
    if any(unit.id not in live for unit in units):
        raise ValueError("Unit is not in this game")
    # Preserve the high-water mark before the highest live ID can disappear.
    game.next_unit_id = max(game.next_unit_id, max(other.id for other in game.units) + 1)
    removed: list[int] = []
    affected: set[int] = set()
    pending = list(reversed(units))
    defeated: list[int] = []
    lost_kings: set[int] = set()
    regicide = bool(game.scenario.options.victory_flags & REGICIDE_MODES)
    while pending:
        dead = pending.pop()
        if live.pop(dead.id, None) is None:
            continue
        tile = game.world.tile_at(dead.x, dead.y)
        land_escort = (tile is not None and not is_water(tile)
                       and game.scenario.rules.units[dead.prototype].domain == UnitDomain.LAND)
        for other in game.units:
            if other.transported_by != dead.id or other.id == dead.id:
                continue
            if land_escort and is_treasure(game, other):
                other.transported_by = None
                other.fortified = False
            else:
                pending.append(other)
        affected.add(dead.owner)
        if regicide and _king(game, dead):
            lost_kings.add(dead.owner)
        clear_unit_missions(game, dead)
        dead.hit_points = 0
        dead.movement_remaining = 0.0
        dead.transported_by = None
        dead.worker_job = None
        dead.worker_progress = 0.0
        dead.action = ''
        dead.fortified = False
        dead.skipped_with_full_movement = False
        dead.defensive_bombards_remaining = 0
        game.units.remove(next(unit for unit in game.units if unit.id == dead.id))
        removed.append(dead.id)
        if any(other.id in live for other in pending):
            continue
        for owner in sorted(affected):
            player = game.players[owner]
            if player.barbarian or player.defeated:
                continue
            if regicide and _has_king(game, owner):
                continue
            if owner in lost_kings:
                from .city_lifecycle import raze_cities
                raze_cities(game, [city for city in game.cities if city.owner == owner])
            elif (any(city.owner == owner and city.size > 0 for city in game.cities)
                  or any(other.owner == owner and game.scenario.rules.units[other.prototype].orders & UnitOrder.BUILD_CITY
                         for other in game.units)):
                continue
            _mark_defeated(game, owner)
            defeated.append(owner)
            pending.extend(other for other in game.units if other.owner == owner)
    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules, game.ownership, game.visibility)
    return game, RemovalResult(tuple(removed), tuple(defeated))


def disband_unit(game: GameState, unit: Unit, *, shield_rate: float | None = None) -> RemovalResult:
    """Convert an owned-city unit to shields, then remove it from play."""
    if not any(other.id == unit.id for other in game.units):
        raise ValueError("Unit is not in this game")
    reward = disband_reward(game, unit, shield_rate=shield_rate)
    city = next((city for city in game.cities if city.owner == unit.owner
                 and (city.x, city.y) == (unit.x, unit.y)), None)
    result = remove_unit(game, unit)
    if city is not None:
        city.shields_stored += reward
    return RemovalResult(result.removed, result.defeated, reward)


def disband_reward(game: GameState, unit: Unit, *, shield_rate: float | None = None) -> int:
    if shield_rate is None:
        rules = game.scenario.rules.global_rules
        shield_rate = rules[0].shield_rate_for_disbanding if rules else 0.25
    if not isfinite(shield_rate) or shield_rate < 0.0:
        raise ValueError("Disband shield rate must be finite and nonnegative")
    city = next((city for city in game.cities if city.owner == unit.owner
                 and (city.x, city.y) == (unit.x, unit.y)), None)
    reward = 0
    if city is not None and city.producing_inflow is None:
        great_wonder = city.producing_building is not None and bool(
            game.scenario.rules.buildings[city.producing_building].effects & BuildingEffect.WONDER)
        if not great_wonder and (city.producing_unit is not None or city.producing_building is not None):
            reward = floor(game.scenario.rules.units[unit.prototype].shield_cost * shield_rate)
    return reward


def eliminate_if_needed(game: GameState, owner: int, *, force: bool = False) -> RemovalResult:
    """Apply elimination after loss of a city, including when no units remain."""
    player = game.players[owner]
    if player.barbarian or player.defeated:
        return RemovalResult((), ())
    if not force and (game.scenario.options.victory_flags & REGICIDE_MODES and _has_king(game, owner)
                      or any(city.owner == owner and city.size > 0 for city in game.cities)
                      or any(unit.owner == owner and game.scenario.rules.units[unit.prototype].orders & UnitOrder.BUILD_CITY
                             for unit in game.units)):
        return RemovalResult((), ())
    _mark_defeated(game, owner)
    result = remove_units(game, [unit for unit in game.units if unit.owner == owner])
    return RemovalResult(result.removed, (owner, *result.defeated))
