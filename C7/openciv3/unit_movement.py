"""Unit movement mutations and resumable routes, independent of Godot."""
from dataclasses import dataclass, replace
from enum import Enum, auto
from random import Random
from typing import TYPE_CHECKING

from .diplomacy_actions import WarDeclaration, establish_contact_state, honor_mutual_protection_state
from .game_state import GameState
from .global_rules import DEFAULT_BARBARIAN_CAMP_GOLD
from .hydrology import is_water, land_strip
from .pathfinding import EPSILON, MovementCosts, UnitPath
from .treasure import TreasureDelivery, deliver_treasure_state, is_treasure, seize_treasure_state
from .unit_animation import UnitActionReplay, UnitMoveReplay, facing_toward, record_unit_action
from .unit_entry import EntryIntent, can_attack_unit, has_hidden_nationality, resolve_entry, transported_units, transports_to_board
from .unit_missions import clear_unit_missions, clear_unit_missions_state
from .unit_rules import UnitAbility, UnitDomain, UnitOrder
from .units import Unit
from .victory import check_victory_point_limit_state
from .visibility import update_visibility
from .world import Overlay, Tile


if TYPE_CHECKING:
    from .combat import CombatResult
    from .city_lifecycle import CityCapture, CityRaid


class MoveStatus(Enum):
    MOVED = auto()
    EXHAUSTED = auto()
    BLOCKED = auto()
    INTERACTION = auto()
    COMBAT = auto()
    KILLED = auto()


@dataclass(frozen=True)
class AttackCue:
    unit: int
    origin: tuple[int, int]
    target: tuple[int, int]
    defender: int


@dataclass(frozen=True)
class MoveResult:
    status: MoveStatus
    intent: EntryIntent
    cost: float = 0.0
    camp_gold: int = 0
    contacts: tuple[int, ...] = ()
    combat: "CombatResult | None" = None
    raid: "CityRaid | None" = None
    attack_cue: AttackCue | None = None
    camp_cleared: bool = False
    protection_wars: tuple[WarDeclaration, ...] = ()
    camp_replay: UnitActionReplay | None = None
    move_replay: UnitMoveReplay | None = None
    treasure_seized: str | None = None
    treasure_delivery: TreasureDelivery | None = None
    city_captured: "CityCapture | None" = None


def board_transport(game: GameState, passenger: Unit, transport: Unit) -> None:
    board_transport_state(game, passenger, transport)


def board_transport_state(game: GameState, passenger: Unit, transport: Unit) -> GameState:
    """Board a chosen transport already sharing the passenger's tile."""
    from .unit_turns import fortify_unit_state

    tile = game.world.tile_at(passenger.x, passenger.y)
    if tile is None or passenger.movement_remaining <= EPSILON or transport not in transports_to_board(game, passenger, tile):
        raise ValueError('This transport is no longer available')
    game, passenger = clear_unit_missions_state(game, passenger)
    passenger.worker_job = None
    passenger.worker_progress = 0.0
    passenger.transported_by = transport.id
    passenger = fortify_unit_state(passenger)
    game = store_moved_unit(game, passenger)
    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                        game.ownership, game.visibility, only_owner=passenger.owner)
    return game


def _discover_neighbors(game: GameState, unit: Unit, tile: Tile) -> tuple[GameState, tuple[int, ...]]:
    owner = game.players[unit.owner]
    if owner.barbarian or owner.defeated or not owner.included or has_hidden_nationality(game, unit):
        return game, ()
    discovered: set[int] = set()
    cities = {city.id: city for city in game.cities}
    for neighbor in game.world.neighbors(tile):
        point = (neighbor.x, neighbor.y)
        others = [other.owner for other in game.units if (other.x, other.y) == point
                  and other.transported_by is None and not has_hidden_nationality(game, other)]
        claim = game.ownership.get(point)
        if claim is not None:
            others.append(cities[claim].owner)
        for other_id in others:
            other = game.players[other_id]
            if other_id == unit.owner or other.barbarian or other.defeated or not other.included:
                continue
            if other_id not in owner.contacts:
                discovered.add(other_id)
            game = establish_contact_state(game, unit.owner, other_id)
    return game, tuple(sorted(discovered))


def move_unit(game: GameState, unit: Unit, destination: Tile | None, *,
              passage: frozenset[int] = frozenset(), camp_gold: int | None = None,
              rng: Random | None = None) -> MoveResult:
    _, _, result = move_unit_state(game, unit, destination, passage=passage, camp_gold=camp_gold, rng=rng)
    return result


def move_unit_state(game: GameState, unit: Unit, destination: Tile | None, *,
                    passage: frozenset[int] = frozenset(), camp_gold: int | None = None,
                    rng: Random | None = None) -> tuple[GameState, Unit, MoveResult]:
    """Execute an adjacent step, resolving combat when an RNG is supplied.

    Without an RNG, hostile entry returns an interaction without mutation.
    Declaring war remains a separate explicit operation.
    Route planning can speculate through fog; execution must respect actual terrain
    and occupants. Rejected steps never charge movement or mutate positions.
    """
    if not any(other.id == unit.id for other in game.units):
        raise ValueError("Unit is not in this game")
    if camp_gold is None:
        rules = game.scenario.rules.global_rules
        camp_gold = rules[0].barbarian_camp_gold if rules else DEFAULT_BARBARIAN_CAMP_GOLD
    if camp_gold < 0:
        raise ValueError("Camp reward cannot be negative")
    source = game.world.tile_at(unit.x, unit.y)
    if source is None:
        raise ValueError("Unit is outside the map")
    if destination is None or destination not in game.world.neighbors(source):
        return game, unit, MoveResult(MoveStatus.BLOCKED, EntryIntent.DISABLED)
    if unit.movement_remaining <= EPSILON:
        return game, unit, MoveResult(MoveStatus.EXHAUSTED, EntryIntent.DISABLED)
    kind = game.scenario.rules.units[unit.prototype]
    if kind.domain == UnitDomain.SEA and land_strip(game.world, source, destination):
        return game, unit, MoveResult(MoveStatus.BLOCKED, EntryIntent.DISABLED)
    intent = resolve_entry(game, unit, destination, respect_fog=False)
    if not intent.peaceful and (intent != EntryIntent.FIGHT or rng is None):
        status = MoveStatus.BLOCKED if intent in (EntryIntent.DISABLED, EntryIntent.NOTICE_PASSAGE) else MoveStatus.INTERACTION
        return game, unit, MoveResult(status, intent)
    game, unit, result = (_combat_move(game, unit, source, destination, rng, passage, camp_gold)
                          if intent == EntryIntent.FIGHT and rng is not None
                          else _enter_tile(game, unit, source, destination, intent, passage, camp_gold))
    delivery = result.treasure_delivery
    if delivery is not None and delivery.points:
        game, victory = check_victory_point_limit_state(game)
        if victory is not None:
            result = replace(result, treasure_delivery=replace(delivery, victory=victory))
    return game, unit, result


def _enter_tile(game: GameState, unit: Unit, source: Tile, destination: Tile, intent: EntryIntent,
                passage: frozenset[int], camp_gold: int) -> tuple[GameState, Unit, MoveResult]:
    movement = MovementCosts(game, unit.owner, passage, unit.prototype, respect_fog=False)
    cost = movement.edge(source, destination)
    if cost < 0:
        raise ValueError("Negative movement cost")
    animate_move = not game.observer_mode and not movement.has_rail_connection(source, destination)
    kind = game.scenario.rules.units[unit.prototype]
    passengers = transported_units(game, unit)
    has_cargo = any(other.transported_by == unit.id and not is_treasure(game, other) for other in passengers)
    if ((has_cargo and (kind.capacity <= 0 or not kind.orders & UnitOrder.UNLOAD))
            or any((other.x, other.y) != (unit.x, unit.y) for other in passengers)):
        raise ValueError("Invalid transport passengers")
    transport_id = unit.transported_by
    if intent == EntryIntent.LOAD:
        game, unit = clear_unit_missions_state(game, unit)
        transport_id = transports_to_board(game, unit, destination)[0].id
    elif not is_water(destination):
        transport_id = None
    unit.previous_x, unit.previous_y = unit.x, unit.y
    unit.x, unit.y = destination.x, destination.y
    passenger_ids = {passenger.id for passenger in passengers}
    for index in range(len(game.units)):
        passenger = game.units[index]
        if passenger.id in passenger_ids:
            passenger.previous_x, passenger.previous_y = passenger.x, passenger.y
            passenger.x, passenger.y = destination.x, destination.y
            game.units[index] = passenger
    unit.worker_job = None
    unit.worker_progress = 0.0
    unit.fortified = transport_id is not None
    unit.facing_override = None
    unit.transported_by = transport_id
    unit.movement_remaining = max(0.0, unit.movement_remaining - cost)
    game = store_moved_unit(game, unit)
    prize = None
    if intent == EntryIntent.FIGHT:
        game, prize = seize_treasure_state(game, unit, hostile_only=True)
    cargo = list(passengers)
    if prize is not None:
        cargo.append(prize)
    game, delivery = deliver_treasure_state(game, unit, cargo)
    reward = 0
    camp_cleared = bool(destination.overlays & Overlay.BARBARIAN_CAMP) and unit.owner != 0
    if camp_cleared:
        reward = camp_gold
        game.players[unit.owner].gold += reward
        cleared = replace(destination, overlays=destination.overlays & ~Overlay.BARBARIAN_CAMP)
        game.world = replace(game.world, tiles=tuple(cleared if tile == destination else tile for tile in game.world.tiles))
        game.scenario.world = game.world
        destination = cleared
        point = (cleared.x, cleared.y)
        for owner in list(game.visibility):
            knowledge = game.visibility[owner]
            if point in knowledge.known_overlays:
                overlays = knowledge.known_overlays[point]
                knowledge.known_overlays[point] = overlays & ~Overlay.BARBARIAN_CAMP
                game.visibility[owner] = knowledge
    game, contacts = _discover_neighbors(game, unit, destination)
    # Movement and its passengers alter sight for this civilization. A camp
    # overlay change was already applied to every player's remembered tile.
    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules, game.ownership,
                                        game.visibility, only_owner=unit.owner)
    camp_replay = record_unit_action(game, unit, 'VICTORY') if camp_cleared else None
    move_replay = None
    if animate_move:
        origin = source.x, source.y
        visible = frozenset((origin, (destination.x, destination.y)))
        if unit.owner != game.human_player:
            visible &= game.visibility[game.human_player].visible
        if visible:
            move_replay = UnitMoveReplay(replace(unit), origin, visible)
    return game, unit, MoveResult(MoveStatus.MOVED, intent, cost, reward, contacts,
                      camp_cleared=camp_cleared, camp_replay=camp_replay, move_replay=move_replay,
                      treasure_seized=None if prize is None else prize.name, treasure_delivery=delivery)


def _combat_move(game: GameState, unit: Unit, source: Tile, destination: Tile,
                 rng: Random, passage: frozenset[int], camp_gold: int) -> tuple[GameState, Unit, MoveResult]:
    # Local imports keep combat's retreat movement dependency acyclic.
    from .combat import CombatOutcome, fight_state
    from .combat_strength import top_defender
    from .city_lifecycle import capture_city_state, ransack_city_state
    from .war_history import remember_losses

    defender = top_defender(game, unit, destination)
    city = next((city for city in game.cities if (city.x, city.y) == (destination.x, destination.y)
                 and game.diplomacy.at_war(unit.owner, city.owner)), None)
    battle: CombatResult | None = None
    cue = None
    combat_cost = 0.0
    if defender is not None and can_attack_unit(game, unit, defender):
        if game.scenario.rules.units[unit.prototype].attack <= 0:
            return game, unit, MoveResult(MoveStatus.BLOCKED, EntryIntent.FIGHT)
        unit.fortified = False
        game, resolved = fight_state(game, unit, defender, rng=rng)
        cue = AttackCue(unit.id, (source.x, source.y), (destination.x, destination.y), defender.id)
        if resolved.outcome == CombatOutcome.ATTACKER_KILLED:
            return game, unit, MoveResult(MoveStatus.KILLED, EntryIntent.FIGHT, combat=resolved, attack_cue=cue)
        if resolved.outcome == CombatOutcome.IMPOSSIBLE:
            return game, unit, MoveResult(MoveStatus.BLOCKED, EntryIntent.FIGHT, combat=resolved)
        attacker = resolved.attacker_state
        if attacker is not None:
            unit = attacker
        combat_cost = 1.0
        unit.movement_remaining = max(0.0, unit.movement_remaining - combat_cost)
        remaining_defender = top_defender(game, unit, destination)
        if resolved.outcome == CombatOutcome.ATTACKER_RETREATED or (
                remaining_defender is not None and can_attack_unit(game, unit, remaining_defender)):
            rotate = bool(game.scenario.rules.units[unit.prototype].abilities & UnitAbility.TURN_TO_ATTACK)
            unit.facing_override = facing_toward(game.world, cue.target, cue.origin, rotate_before_attack=rotate)
            game = store_moved_unit(game, unit)
            return game, unit, MoveResult(MoveStatus.COMBAT, EntryIntent.FIGHT, combat_cost, combat=resolved, attack_cue=cue)
        battle = resolved
    # Winning units may advance even if combat consumed their last movement point.
    game, unit, result = _enter_tile(game, unit, source, destination, EntryIntent.FIGHT, passage, camp_gold)
    capture: CityCapture | None = None
    raid: CityRaid | None = None
    wars: tuple[WarDeclaration, ...] = ()
    if city is not None and any(other.id == city.id for other in game.cities):
        if unit.owner == 0:
            game, city_raid = ransack_city_state(game, unit, city)
            raid = city_raid
        else:
            if battle is None or defender is None or defender.owner != city.owner:
                game, wars = honor_mutual_protection_state(game, unit.owner, city.owner, (city.x, city.y), rng=rng)
            if game.diplomacy.experimental and city.owner > 0:
                game = remember_losses(game, city.owner, unit.owner, cities=1)
            scoring = game.scenario.victory_point_rules
            if scoring is not None and not game.game_over:
                game.players[unit.owner].victory_points += scoring.city * city.size
            game, conquest = capture_city_state(game, city, unit.owner)
            capture = conquest
    return game, unit, replace(result, status=MoveStatus.KILLED if raid is not None else MoveStatus.MOVED,
                   cost=result.cost + combat_cost, combat=battle, city_captured=capture, raid=raid,
                   attack_cue=cue, protection_wars=wars,
                   move_replay=result.move_replay if raid is None else None)


def store_moved_unit(game: GameState, unit: Unit) -> GameState:
    index = next((index for index, candidate in enumerate(game.units) if candidate.id == unit.id), None)
    if index is not None:
        game.units[index] = unit
    return game


def apply_move_result(unit: Unit, point: tuple[int, int], result: MoveResult) -> Unit:
    if result.status == MoveStatus.MOVED and (unit.x, unit.y) != point:
        unit.previous_x, unit.previous_y = unit.x, unit.y
        unit.x, unit.y = point
        unit.movement_remaining = max(0.0, unit.movement_remaining - result.cost)
    return unit


@dataclass(frozen=True)
class PathProgress:
    remaining: UnitPath
    moves: tuple[MoveResult, ...]
    stopped: MoveResult | None
    cancelled: bool = False


def follow_path(game: GameState, unit: Unit, path: UnitPath, *,
                passage: frozenset[int] = frozenset(), camp_gold: int | None = None,
                rng: Random | None = None) -> PathProgress:
    _, _, progress = follow_path_state(game, unit, path, passage=passage, camp_gold=camp_gold, rng=rng)
    return progress


def follow_path_state(game: GameState, unit: Unit, path: UnitPath, *,
                      passage: frozenset[int] = frozenset(), camp_gold: int | None = None,
                      rng: Random | None = None) -> tuple[GameState, Unit, PathProgress]:
    """Run available steps, preserving a blocked or exhausted step for the caller."""
    moves: list[MoveResult] = []
    if not path.reachable:
        return game, unit, PathProgress(path, (), MoveResult(MoveStatus.BLOCKED, EntryIntent.DISABLED))
    for index, point in enumerate(path.steps):
        tile = game.world.tile_at(*point)
        game, unit, result = move_unit_state(game, unit, tile, passage=passage, camp_gold=camp_gold, rng=rng)
        if result.combat is not None or result.raid is not None or result.city_captured is not None:
            if result.status == MoveStatus.MOVED:
                moves.append(result)
            return game, unit, PathProgress(UnitPath(path.destination, (), False), tuple(moves), result, cancelled=True)
        if result.status != MoveStatus.MOVED:
            return game, unit, PathProgress(UnitPath(path.destination, path.steps[index:], True), tuple(moves), result)
        moves.append(result)
        if result.treasure_delivery is not None and result.treasure_delivery.victory is not None:
            return game, unit, PathProgress(UnitPath(path.destination, (), False), tuple(moves), None, cancelled=True)
        if result.intent == EntryIntent.LOAD and index + 1 < len(path.steps):
            return game, unit, PathProgress(UnitPath(path.destination, (), False), tuple(moves), None, cancelled=True)
    return game, unit, PathProgress(UnitPath(path.destination, (), True), tuple(moves), None)
