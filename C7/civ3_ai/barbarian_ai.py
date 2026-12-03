"""Barbarian activity strategies using shared typed movement plans."""
from dataclasses import dataclass
from enum import Enum
from random import Random

from .combat_ai import advance_combat_plan_state, plan_combat
from .explorer_ai import advance_exploration_plan, clear_exploration_target, plan_exploration_state
from openciv3.game_state import GameState
from openciv3.pathfinding import EPSILON
from openciv3.turn_phases import end_player_movement_state
from openciv3.unit_movement import MoveResult, MoveStatus
from openciv3.unit_rules import UnitAbility
from openciv3.unit_turns import fortify_on_map_state, wake_unit_state
from openciv3.units import Unit
from openciv3.visibility import unit_sight, update_visibility
from openciv3.world import Overlay


class BarbarianAction(Enum):
    SLEEP = 'sleep'
    DEFEND = 'defend'
    ATTACK = 'attack'
    EXPLORE = 'explore'


@dataclass(frozen=True)
class BarbarianTurn:
    unit: int
    action: BarbarianAction
    moves: tuple[MoveResult, ...] = ()


def should_wake(game: GameState, unit: Unit) -> bool:
    tile = game.world.tile_at(unit.x, unit.y)
    if tile is None:
        raise ValueError('Barbarian is outside the map')
    rules = game.scenario.rules
    radar = any((other.x, other.y) == (tile.x, tile.y) and rules.units[other.prototype].abilities & UnitAbility.RADAR
                for other in game.units)
    radius = rules.global_rules[0].radar_tile_visibility if rules.global_rules else 2
    visible = unit_sight(game.world, tile, radar=radar, radar_radius=radius, terrains=rules.terrains)
    return any(point in game.ownership for point in visible) or any(
        other.owner != unit.owner and (other.x, other.y) in visible for other in game.units)


def play_barbarian_unit_state(game: GameState, unit: Unit, *, rng: Random) -> tuple[GameState, Unit, BarbarianTurn]:
    if unit.owner != 0 or not any(other.id == unit.id for other in game.units):
        raise ValueError('Expected a live barbarian unit')
    activity = game.barbarian_activity
    if activity not in (-1, 0, 1, 2, 3):
        raise ValueError('Invalid barbarian activity')
    if activity == -1:
        return game, unit, BarbarianTurn(unit.id, BarbarianAction.SLEEP)
    if should_wake(game, unit):
        unit = wake_unit_state(unit)
    if unit.fortified:
        return game, unit, BarbarianTurn(unit.id, BarbarianAction.SLEEP)
    tile = game.world.tile_at(unit.x, unit.y)
    assert tile is not None
    alone_in_camp = bool(tile.overlays & Overlay.BARBARIAN_CAMP) and sum(
        (other.x, other.y) == (unit.x, unit.y) for other in game.units) == 1
    game = clear_exploration_target(game, unit)
    if not alone_in_camp:
        combat = plan_combat(game, unit)
        engage = combat is not None and activity != 0 and (activity == 3 or rng.randrange(100) < (75 if activity == 2 else 50))
        if engage:
            moves: list[MoveResult] = []
            while combat is not None and unit.movement_remaining > EPSILON:
                game, step = advance_combat_plan_state(game, unit, combat, rng=rng)
                combat = step.plan
                if step.unit is not None:
                    unit = step.unit
                if step.movement is not None:
                    moves.append(step.movement)
                    if step.movement.status == MoveStatus.EXHAUSTED:
                        break
            return game, unit, BarbarianTurn(unit.id, BarbarianAction.ATTACK, tuple(moves))
        explore = activity != 0 and rng.randrange(100) < (50 if activity == 3 else 75)
        if explore:
            game, exploration = plan_exploration_state(game, unit)
            if exploration is not None:
                moves = []
                while exploration is not None and unit.movement_remaining > EPSILON:
                    result = advance_exploration_plan(game, unit, exploration, rng=rng)
                    if result.game is not None:
                        game = result.game
                    exploration = result.plan
                    if result.unit is not None:
                        unit = result.unit
                    if result.movement is not None:
                        moves.append(result.movement)
                        if result.movement.status == MoveStatus.EXHAUSTED:
                            break
                return game, unit, BarbarianTurn(unit.id, BarbarianAction.EXPLORE, tuple(moves))
    if unit.movement_remaining <= EPSILON:
        return game, unit, BarbarianTurn(unit.id, BarbarianAction.SLEEP)
    game, unit = fortify_on_map_state(game, unit)
    return game, unit, BarbarianTurn(unit.id, BarbarianAction.DEFEND)


def play_barbarian_unit(game: GameState, unit: Unit, *, rng: Random) -> BarbarianTurn:
    _, _, report = play_barbarian_unit_state(game, unit, rng=rng)
    return report


def play_barbarian_turn(game: GameState, *, rng: Random) -> tuple[BarbarianTurn, ...]:
    game, reports = play_barbarian_turn_state(game, rng=rng)
    return reports


def play_barbarian_turn_state(game: GameState, *, rng: Random) -> tuple[GameState, tuple[BarbarianTurn, ...]]:
    """Play the barbarian movement phase once; the initial skipped phase stays skipped."""
    if game.players[0].has_played_current_turn:
        raise ValueError('Barbarian movement phase already ended')
    reports: list[BarbarianTurn] = []
    for unit in list(game.units):
        if unit.owner != 0 or not any(other.id == unit.id for other in game.units):
            continue
        game, unit, report = play_barbarian_unit_state(game, unit, rng=rng)
        reports.append(report)
        unit_index = next((index for index, candidate in enumerate(game.units) if candidate.id == unit.id), None)
        if unit_index is not None:
            game.units[unit_index] = unit
    if reports:
        game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                            game.ownership, game.visibility, only_owner=0)
    game, movement_end = end_player_movement_state(game, 0, rng=rng)
    return game, tuple(reports)
