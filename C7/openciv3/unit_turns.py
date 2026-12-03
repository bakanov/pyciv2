"""Unit turn boundaries, resting, and terrain/building-dependent recovery."""
from .building_effects import effective_buildings
from .building_rules import BuildingEffect as E
from .game_state import GameState
from .global_rules import HealingRates as HealingRates
from .naval_risk import movement_allowance
from .unit_animation import queue_unit_sound_state
from .unit_rules import UnitDomain
from .units import Unit


def max_hit_points(game: GameState, unit: Unit) -> int:
    rules = game.scenario.rules
    return rules.experience_levels[unit.experience].base_hit_points + rules.units[unit.prototype].hp_bonus


def healing_rate(game: GameState, unit: Unit, rates: HealingRates | None = None) -> int:
    rules = game.scenario.rules
    if rates is None:
        rates = rules.global_rules[0].healing_rates if rules.global_rules else HealingRates()
    known = game.players[unit.owner].known_technologies
    kind = rules.units[unit.prototype]
    city = next((city for city in game.cities if (city.x, city.y) == (unit.x, unit.y)), None)
    if city is not None and not game.diplomacy.at_war(unit.owner, city.owner):
        if city.owner == unit.owner:
            repair = {UnitDomain.LAND: E.VETERAN_GROUND_UNITS,
                      UnitDomain.SEA: E.VETERAN_SEA_UNITS,
                      UnitDomain.AIR: E.VETERAN_AIR_UNITS}[kind.domain]
            for item in effective_buildings(city, game.cities, game.players, game.world, rules):
                building = rules.buildings[item.building]
                if building.effects & repair and building.rendered_obsolete_by not in known:
                    return max(0, max_hit_points(game, unit) - unit.hit_points)
        return rates.city
    if kind.domain == UnitDomain.SEA:
        return 0
    claim = game.ownership.get((unit.x, unit.y))
    if claim is None:
        return rates.neutral
    territory = next(city.owner for city in game.cities if city.id == claim)
    if territory == unit.owner:
        return rates.friendly
    if not game.diplomacy.at_war(unit.owner, territory):
        return rates.neutral
    for city in game.cities:
        if city.owner != unit.owner:
            continue
        for item in city.buildings:
            building = rules.buildings[item.building]
            if building.effects & E.ALLOWS_ENEMY_TERRITORY_HEALING and building.rendered_obsolete_by not in known:
                return max(rates.neutral, rates.hostile)
    return rates.hostile


def skip_unit_turn(game: GameState, unit: Unit) -> Unit:
    unit.skipped_with_full_movement |= unit.movement_remaining >= movement_allowance(game, unit)
    unit.movement_remaining = 0.0
    return unit


def fortify_unit_state(unit: Unit) -> Unit:
    unit.fortified = True
    unit.facing_override = 'SE'
    return unit


def fortify_on_map_state(game: GameState, unit: Unit) -> tuple[GameState, Unit]:
    was_fortified = unit.fortified
    unit = fortify_unit_state(unit)
    if not was_fortified:
        game = queue_unit_sound_state(game, unit, 'FORTIFY')
    return game, unit


def fortify_unit(unit: Unit, *, game: GameState | None = None) -> None:
    if game is None:
        fortify_unit_state(unit)
    else:
        fortify_on_map_state(game, unit)


def wake_unit_state(unit: Unit) -> Unit:
    unit.fortified = False
    return unit


def wake_unit(unit: Unit) -> None:
    wake_unit_state(unit)
    return


def begin_unit_turn_state(game: GameState, unit: Unit, *, skip: bool = False,
                          rates: HealingRates | None = None) -> tuple[Unit, int]:
    """Heal eligible resting units, reset movement/bombardment, return HP gained.

    A forced skipped turn grants no healing. Explicitly skipping with all moves
    preserves resting eligibility; skipping after moving does not.
    """
    movement = movement_allowance(game, unit)
    healed = 0
    if not skip and (unit.movement_remaining >= movement or unit.skipped_with_full_movement):
        maximum = max_hit_points(game, unit)
        if unit.hit_points < maximum:
            healed = min(maximum - unit.hit_points, healing_rate(game, unit, rates))
            unit.hit_points += healed
        unit.hit_points = min(unit.hit_points, maximum)
    unit.skipped_with_full_movement = False
    unit.movement_remaining = 0.0 if skip else float(movement)
    unit.defensive_bombards_remaining = 1
    return unit, healed


def begin_unit_turn(game: GameState, unit: Unit, *, skip: bool = False,
                    rates: HealingRates | None = None) -> int:
    _, healed = begin_unit_turn_state(game, unit, skip=skip, rates=rates)
    return healed


def skip_initial_unit_turns(game: GameState) -> None:
    if game.turn == 0:
        skipped_owners = {player.civilization for player in game.players if player.sits_out_first_turn}
        for unit in game.units:
            if unit.owner in skipped_owners:
                begin_unit_turn(game, unit, skip=True)


def begin_player_unit_turn_state(game: GameState, owner: int, *, skip: bool = False,
                                 rates: HealingRates | None = None) -> tuple[GameState, int]:
    healed = 0
    for index, unit in enumerate(game.units):
        if unit.owner != owner:
            continue
        updated, gained = begin_unit_turn_state(game, unit, skip=skip, rates=rates)
        game.units[index] = updated
        healed += gained
    return game, healed


def begin_player_unit_turn(game: GameState, owner: int, *, skip: bool = False,
                           rates: HealingRates | None = None) -> int:
    """Reset one player's units; the turn coordinator decides first-turn skipping."""
    return sum(begin_unit_turn(game, unit, skip=skip, rates=rates)
               for unit in game.units if unit.owner == owner)
