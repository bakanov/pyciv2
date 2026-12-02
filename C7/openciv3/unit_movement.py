"""Unit movement mutations and resumable routes, independent of Godot."""
from dataclasses import dataclass, replace
from enum import Enum, auto
from random import Random
from typing import TYPE_CHECKING

from .diplomacy_actions import WarDeclaration, establish_contact, honor_mutual_protection
from .game_state import GameState
from .global_rules import DEFAULT_BARBARIAN_CAMP_GOLD
from .hydrology import is_water, land_strip
from .pathfinding import EPSILON, MovementCosts, UnitPath
from .treasure import TreasureDelivery, deliver_treasure, is_treasure, seize_treasure
from .unit_animation import UnitActionReplay, UnitMoveReplay, facing_toward, record_unit_action
from .unit_entry import EntryIntent, can_attack_unit, has_hidden_nationality, resolve_entry, transported_units, transports_to_board
from .unit_missions import clear_unit_missions
from .unit_rules import UnitAbility, UnitDomain, UnitOrder
from .units import Unit
from .victory import check_victory_point_limit
from .visibility import update_visibility
from .world import Overlay, Tile


if TYPE_CHECKING:
    from .combat import CombatResult
    from .city_lifecycle import CityDestruction, CityRaid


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
    city_destroyed: "CityDestruction | None" = None
    raid: "CityRaid | None" = None
    attack_cue: AttackCue | None = None
    camp_cleared: bool = False
    protection_wars: tuple[WarDeclaration, ...] = ()
    camp_replay: UnitActionReplay | None = None
    move_replay: UnitMoveReplay | None = None
    treasure_seized: str | None = None
    treasure_delivery: TreasureDelivery | None = None


def board_transport(game: GameState, passenger: Unit, transport: Unit) -> None:
    """Board a chosen transport already sharing the passenger's tile."""
    from .unit_turns import fortify_unit
    from .worker_jobs import cancel_worker_job

    tile = game.world.tile_at(passenger.x, passenger.y)
    if tile is None or passenger.movement_remaining <= EPSILON or transport not in transports_to_board(game, passenger, tile):
        raise ValueError('This transport is no longer available')
    clear_unit_missions(game, passenger)
    cancel_worker_job(passenger)
    passenger.transported_by = transport.id
    fortify_unit(passenger)
    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                        game.ownership, game.visibility, only_owner=passenger.owner)


def _discover_neighbors(game: GameState, unit: Unit, tile: Tile) -> tuple[int, ...]:
    owner = game.players[unit.owner]
    if owner.barbarian or owner.defeated or not owner.included or has_hidden_nationality(game, unit):
        return ()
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
            establish_contact(game, unit.owner, other_id)
    return tuple(sorted(discovered))


def move_unit(game: GameState, unit: Unit, destination: Tile | None, *,
              passage: frozenset[int] = frozenset(), camp_gold: int | None = None,
              rng: Random | None = None) -> MoveResult:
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
        return MoveResult(MoveStatus.BLOCKED, EntryIntent.DISABLED)
    if unit.movement_remaining <= EPSILON:
        return MoveResult(MoveStatus.EXHAUSTED, EntryIntent.DISABLED)
    kind = game.scenario.rules.units[unit.prototype]
    if kind.domain == UnitDomain.SEA and land_strip(game.world, source, destination):
        return MoveResult(MoveStatus.BLOCKED, EntryIntent.DISABLED)
    intent = resolve_entry(game, unit, destination, respect_fog=False)
    if intent == EntryIntent.FIGHT and rng is not None:
        result = _combat_move(game, unit, source, destination, rng, passage, camp_gold)
    elif not intent.peaceful:
        status = MoveStatus.BLOCKED if intent == EntryIntent.DISABLED else MoveStatus.INTERACTION
        return MoveResult(status, intent)
    else:
        result = _enter_tile(game, unit, source, destination, intent, passage, camp_gold)
    delivery = result.treasure_delivery
    if delivery is not None and delivery.points and (victory := check_victory_point_limit(game)) is not None:
        result = replace(result, treasure_delivery=replace(delivery, victory=victory))
    return result


def _enter_tile(game: GameState, unit: Unit, source: Tile, destination: Tile, intent: EntryIntent,
                passage: frozenset[int], camp_gold: int) -> MoveResult:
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
        clear_unit_missions(game, unit)
        transport_id = transports_to_board(game, unit, destination)[0].id
    elif not is_water(destination):
        transport_id = None
    for moved in (unit, *passengers):
        moved.previous_x, moved.previous_y = moved.x, moved.y
        moved.x, moved.y = destination.x, destination.y
    unit.worker_job = None
    unit.worker_progress = 0.0
    unit.fortified = transport_id is not None
    unit.facing_override = None
    unit.transported_by = transport_id
    unit.movement_remaining = max(0.0, unit.movement_remaining - cost)
    prize = seize_treasure(game, unit, hostile_only=True) if intent == EntryIntent.FIGHT else None
    delivery = deliver_treasure(game, unit, passengers if prize is None else (*passengers, prize))
    reward = 0
    camp_cleared = bool(destination.overlays & Overlay.BARBARIAN_CAMP) and unit.owner != 0
    if camp_cleared:
        reward = camp_gold
        game.players[unit.owner].gold += reward
        cleared = replace(destination, overlays=destination.overlays & ~Overlay.BARBARIAN_CAMP)
        game.world = replace(game.world, tiles=tuple(cleared if tile == destination else tile for tile in game.world.tiles))
        game.scenario.world = game.world
        destination = cleared
        for knowledge in game.visibility.values():
            point = (cleared.x, cleared.y)
            if point in knowledge.known_overlays:
                overlays = knowledge.known_overlays[point]
                knowledge.known_overlays[point] = overlays & ~Overlay.BARBARIAN_CAMP
    contacts = _discover_neighbors(game, unit, destination)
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
    return MoveResult(MoveStatus.MOVED, intent, cost, reward, contacts,
                      camp_cleared=camp_cleared, camp_replay=camp_replay, move_replay=move_replay,
                      treasure_seized=None if prize is None else prize.name, treasure_delivery=delivery)


def _combat_move(game: GameState, unit: Unit, source: Tile, destination: Tile,
                 rng: Random, passage: frozenset[int], camp_gold: int) -> MoveResult:
    # Local imports keep combat's retreat movement dependency acyclic.
    from .combat import CombatOutcome, fight
    from .combat_strength import top_defender
    from .city_lifecycle import destroy_city, ransack_city

    defender = top_defender(game, unit, destination)
    city = next((city for city in game.cities if (city.x, city.y) == (destination.x, destination.y)
                 and game.diplomacy.at_war(unit.owner, city.owner)), None)
    battle = None
    cue = None
    combat_cost = 0.0
    if defender is not None and can_attack_unit(game, unit, defender):
        if game.scenario.rules.units[unit.prototype].attack <= 0:
            return MoveResult(MoveStatus.BLOCKED, EntryIntent.FIGHT)
        unit.fortified = False
        battle = fight(game, unit, defender, rng=rng)
        cue = AttackCue(unit.id, (source.x, source.y), (destination.x, destination.y), defender.id)
        if battle.outcome == CombatOutcome.ATTACKER_KILLED:
            return MoveResult(MoveStatus.KILLED, EntryIntent.FIGHT, combat=battle, attack_cue=cue)
        if battle.outcome == CombatOutcome.IMPOSSIBLE:
            return MoveResult(MoveStatus.BLOCKED, EntryIntent.FIGHT, combat=battle)
        combat_cost = 1.0
        unit.movement_remaining = max(0.0, unit.movement_remaining - combat_cost)
        if battle.outcome == CombatOutcome.ATTACKER_RETREATED or top_defender(game, unit, destination) is not None:
            rotate = bool(game.scenario.rules.units[unit.prototype].abilities & UnitAbility.TURN_TO_ATTACK)
            unit.facing_override = facing_toward(game.world, cue.target, cue.origin, rotate_before_attack=rotate)
            return MoveResult(MoveStatus.COMBAT, EntryIntent.FIGHT, combat_cost, combat=battle, attack_cue=cue)
    # Winning units may advance even if combat consumed their last movement point.
    result = _enter_tile(game, unit, source, destination, EntryIntent.FIGHT, passage, camp_gold)
    destroyed = None
    raid = None
    wars: tuple[WarDeclaration, ...] = ()
    if city is not None and any(other.id == city.id for other in game.cities):
        if unit.owner == 0:
            raid = ransack_city(game, unit, city)
        else:
            if battle is None or defender is None or defender.owner != city.owner:
                wars = honor_mutual_protection(game, unit.owner, city.owner, (city.x, city.y), rng=rng)
            scoring = game.scenario.victory_point_rules
            if scoring is not None and not game.game_over:
                game.players[unit.owner].victory_points += scoring.city * city.size
            destroyed = destroy_city(game, city, conquered=True)
    return replace(result, status=MoveStatus.KILLED if raid is not None else MoveStatus.MOVED,
                   cost=result.cost + combat_cost, combat=battle, city_destroyed=destroyed, raid=raid,
                   attack_cue=cue, protection_wars=wars,
                   move_replay=result.move_replay if raid is None else None)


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
    """Run available steps, preserving a blocked or exhausted step for the caller."""
    moves: list[MoveResult] = []
    if not path.reachable:
        return PathProgress(path, (), MoveResult(MoveStatus.BLOCKED, EntryIntent.DISABLED))
    for index, point in enumerate(path.steps):
        result = move_unit(game, unit, game.world.tile_at(*point), passage=passage, camp_gold=camp_gold, rng=rng)
        if result.combat is not None or result.raid is not None:
            if result.status == MoveStatus.MOVED:
                moves.append(result)
            return PathProgress(UnitPath(path.destination, (), False), tuple(moves), result, cancelled=True)
        if result.status != MoveStatus.MOVED:
            return PathProgress(UnitPath(path.destination, path.steps[index:], True), tuple(moves), result)
        moves.append(result)
        if result.treasure_delivery is not None and result.treasure_delivery.victory is not None:
            return PathProgress(UnitPath(path.destination, (), False), tuple(moves), None, cancelled=True)
        if result.intent == EntryIntent.LOAD and index + 1 < len(path.steps):
            return PathProgress(UnitPath(path.destination, (), False), tuple(moves), None, cancelled=True)
    return PathProgress(UnitPath(path.destination, (), True), tuple(moves), None)
