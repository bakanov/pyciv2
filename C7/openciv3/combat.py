"""Direct combat rounds, defensive bombard, retreat, and victory effects."""
from dataclasses import dataclass, replace
from enum import Enum, auto
from random import Random

from .combat_strength import CombatRole, combat_strength
from .diplomacy_actions import WarDeclaration, honor_mutual_protection_state
from .game_state import GameState
from .golden_age import start_golden_age_state
from strategy.grid_geometry import axis_delta
from .treasure import is_treasure
from .unit_entry import can_attack_unit, transported_units
from .unit_lifecycle import RemovalResult, remove_units_state
from .unit_movement import MoveStatus, move_unit_state, store_moved_unit
from .unit_animation import CombatReplay, UnitActionReplay, record_combat
from .unit_rules import UnitAbility, UnitDomain
from .units import Unit
from .victory import score_unit_defeat_state
from .war_history import remember_losses, unit_strength


class CombatOutcome(Enum):
    IMPOSSIBLE = auto()
    ATTACKER_KILLED = auto()
    DEFENDER_KILLED = auto()
    ATTACKER_RETREATED = auto()
    DEFENDER_RETREATED = auto()


@dataclass(frozen=True)
class Promotion:
    unit_id: int
    owner: int
    unit_name: str
    rank: str


@dataclass(frozen=True)
class CombatResult:
    outcome: CombatOutcome
    rounds: int = 0
    bombarder: int | None = None
    bombard_hit: bool = False
    promotion: Promotion | None = None
    removal: RemovalResult | None = None
    protection_wars: tuple[WarDeclaration, ...] = ()
    captured_unit: int | None = None
    golden_age_started: int | None = None
    attacker_state: Unit | None = None
    defender_state: Unit | None = None
    replay: CombatReplay | None = None
    retreat_camp_gold: int | None = None
    retreat_camp_replay: UnitActionReplay | None = None
    captured_ship: bool = False

    @property
    def promoted(self) -> int | None:
        return None if self.promotion is None else self.promotion.unit_id


def retreat_chance(game: GameState, unit: Unit, opponent: Unit) -> float:
    rules = game.scenario.rules
    if rules.units[unit.prototype].movement <= 1 or rules.units[opponent.prototype].movement > 1:
        return 0.0
    return rules.experience_levels[unit.experience].retreat_bonus / 100


def promote(game: GameState, unit: Unit) -> bool:
    _, promoted = _promote(game, unit)
    return promoted


def _promote(game: GameState, unit: Unit) -> tuple[Unit, bool]:
    if unit.experience + 1 >= len(game.scenario.rules.experience_levels):
        return unit, False
    unit.experience += 1
    unit.hit_points += 1
    return unit, True


def roll_promotion(game: GameState, unit: Unit, opponent: Unit, rng: Random) -> Promotion | None:
    _, promotion = _roll_promotion(game, unit, opponent, rng)
    return promotion


def _roll_promotion(game: GameState, unit: Unit, opponent: Unit, rng: Random) -> tuple[Unit, Promotion | None]:
    if unit.owner == 0:
        return unit, None
    chance = game.scenario.rules.experience_levels[unit.experience].promotion_chance
    if chance is None:
        # Conquests BIQ experience records have no promotion probability.
        chances = (0.5, 0.25, 0.125, 0.0)
        chance = chances[unit.experience] if unit.experience < len(chances) else 0.0
    if opponent.owner == 0:
        chance /= 2
    if 'Militaristic' in game.scenario.civilizations[unit.owner].traits:
        chance *= 2
    if rng.random() >= chance:
        return unit, None
    unit, promoted = _promote(game, unit)
    if not promoted:
        return unit, None
    rank = game.scenario.rules.experience_levels[unit.experience].name
    return unit, Promotion(unit.id, unit.owner, unit.name, rank)


def _capture_defeated_unit(game: GameState, victor: Unit, defeated: Unit,
                           rng: Random) -> tuple[GameState, int | None, tuple[Unit, ...]]:
    rules = game.scenario.rules
    result = rules.units[victor.prototype].enslave_result
    if not 0 <= result < len(rules.units) or rng.random() >= 1 / 3:
        return game, None, ()
    kind = rules.units[result]
    if kind.domain == UnitDomain.SEA and rules.units[defeated.prototype].domain == UnitDomain.SEA:
        cargo = transported_units(game, defeated)
        if any(is_treasure(game, unit) for unit in cargo):
            captured_ids: dict[int, int] = {}
            # Move the ship and its cargo together, preserving nested escorts.
            for unit in (defeated, *cargo):
                game, new_id = game.allocate_unit_id_state()
                captured_ids[unit.id] = new_id
                parent = captured_ids[unit.transported_by] if unit.transported_by is not None else None
                game.units.append(Unit(new_id, unit.prototype, victor.owner, unit.nationality, unit.name,
                                       victor.x, victor.y, victor.x, victor.y, unit.experience,
                                       max(1, unit.hit_points), 0.0, transported_by=parent, fortified=parent is not None))
            return game, captured_ids[defeated.id], cargo
    experience = rules.global_rules[0].default_unit_experience if rules.global_rules else 0
    game, unit_id = game.allocate_unit_id_state()
    game.units.append(Unit(unit_id, result, victor.owner, defeated.nationality, kind.name,
                           victor.x, victor.y, victor.x, victor.y, experience,
                           rules.experience_levels[experience].base_hit_points + kind.hp_bonus, 0.0))
    return game, unit_id, ()


def fight(game: GameState, attacker: Unit, defender: Unit, *, rng: Random) -> CombatResult:
    _, result = fight_state(game, attacker, defender, rng=rng)
    return result


def fight_state(game: GameState, attacker: Unit, defender: Unit, *, rng: Random) -> tuple[GameState, CombatResult]:
    """Resolve an adjacent battle; movement cost and advancing belong to the caller.

    A defending retreat counts only after the unit actually moves. This avoids
    the legacy success result when its movement was exhausted or blocked.
    """
    impossible = CombatResult(CombatOutcome.IMPOSSIBLE)
    if not any(unit.id == attacker.id for unit in game.units) or not any(unit.id == defender.id for unit in game.units):
        return game, impossible
    rules = game.scenario.rules
    attack_kind, defense_kind = rules.units[attacker.prototype], rules.units[defender.prototype]
    origin = game.world.tile_at(attacker.x, attacker.y)
    target = game.world.tile_at(defender.x, defender.y)
    if (origin is None or target is None or target not in game.world.neighbors(origin)
            or attacker.hit_points <= 0 or defender.hit_points <= 0 or attack_kind.attack <= 0
            or defender.transported_by is not None or attack_kind.domain != defense_kind.domain
            or not can_attack_unit(game, attacker, defender)):
        return game, impossible
    attack = combat_strength(game, attacker, CombatRole.ATTACK, opponent=defender)
    defense = combat_strength(game, defender, CombatRole.DEFENSE, opponent=attacker, attack_from=origin)
    if attack + defense <= 0:
        return game, impossible
    replay = record_combat(game, attacker, defender, (target.x, target.y))
    health: list[tuple[int, int]] = []
    game, wars = honor_mutual_protection_state(game, attacker.owner, defender.owner, (target.x, target.y), rng=rng)
    odds = attack / (attack + defense)
    bombarder: Unit | None = None
    bombard_strength = 0.0
    for unit in game.units:
        if (unit.id == defender.id or unit.transported_by is not None or (unit.x, unit.y) != (defender.x, defender.y)
                or unit.defensive_bombards_remaining <= 0):
            continue
        if not game.diplomacy.at_war(attacker.owner, unit.owner):
            continue
        strength = combat_strength(game, unit, CombatRole.DEFENSIVE_BOMBARD)
        if strength > bombard_strength:
            bombarder, bombard_strength = unit, strength
    fired: int | None = None
    hit = False
    if bombarder is not None and attacker.hit_points > 1:
        fired = bombarder.id
        resistance = combat_strength(game, attacker, CombatRole.DEFENSIVE_BOMBARD_DEFENSE, attack_from=target)
        hit = rng.random() < bombard_strength / (bombard_strength + resistance)
        attacker.hit_points -= int(hit)
        bombarder.defensive_bombards_remaining -= 1
        game = store_moved_unit(game, bombarder)
        if replay is not None:
            replay = replace(replay, bombarder=replace(bombarder), defensive_hit=hit)
    retreat_eligible = defender.hit_points > 1 and not any(
        (city.x, city.y) == (defender.x, defender.y) for city in game.cities)
    rounds = 0
    outcome = CombatOutcome.DEFENDER_KILLED
    while True:
        rounds += 1
        if rng.random() < odds:
            if retreat_eligible and defender.hit_points == 1 and rng.random() < retreat_chance(game, defender, attacker):
                dx = axis_delta(target.x, origin.x, game.world.width, game.world.wrap_x)
                dy = axis_delta(target.y, origin.y, game.world.height, game.world.wrap_y)
                destination = game.world.tile_at(target.x + dx, target.y + dy)
                game, defender, retreat = move_unit_state(game, defender, destination)
                if retreat.status == MoveStatus.MOVED:
                    game = store_moved_unit(game, attacker)
                    if replay is not None:
                        health.append((attacker.hit_points, defender.hit_points))
                        replay = replace(replay, health_after_rounds=tuple(health), retreat=(defender.x, defender.y))
                    return game, CombatResult(CombatOutcome.DEFENDER_RETREATED, rounds, fired, hit, protection_wars=wars,
                                        attacker_state=attacker, defender_state=defender, replay=replay,
                                        retreat_camp_gold=retreat.camp_gold if retreat.camp_cleared else None,
                                        retreat_camp_replay=retreat.camp_replay)
            defender.hit_points -= 1
        else:
            if attacker.hit_points == 1 and rng.random() < retreat_chance(game, attacker, defender):
                if replay is not None:
                    health.append((attacker.hit_points, defender.hit_points))
                    replay = replace(replay, health_after_rounds=tuple(health))
                game = store_moved_unit(game, attacker)
                game = store_moved_unit(game, defender)
                return game, CombatResult(CombatOutcome.ATTACKER_RETREATED, rounds, fired, hit, protection_wars=wars,
                                    attacker_state=attacker, defender_state=defender, replay=replay)
            attacker.hit_points -= 1
        if replay is not None:
            health.append((attacker.hit_points, defender.hit_points))
        if defender.hit_points <= 0:
            break
        if attacker.hit_points <= 0:
            outcome = CombatOutcome.ATTACKER_KILLED
            break
    dead, survivor = (attacker, defender) if outcome == CombatOutcome.ATTACKER_KILLED else (defender, attacker)
    survivor, promotion = _roll_promotion(game, survivor, dead, rng)
    game = store_moved_unit(game, survivor)
    if outcome == CombatOutcome.ATTACKER_KILLED:
        defender = survivor
    else:
        attacker = survivor
    if replay is not None:
        replay = replace(replay, health_after_rounds=tuple(health),
                         promoted_unit=replace(survivor) if promotion is not None else None)
    game = score_unit_defeat_state(game, survivor.owner, dead.prototype)
    rules = game.scenario.rules
    age_started: int | None = None
    if (not game.players[dead.owner].barbarian
            and rules.units[survivor.prototype].abilities & UnitAbility.STARTS_GOLDEN_AGE):
        game, started = start_golden_age_state(game, survivor.owner)
        if started:
            age_started = survivor.owner
    game, captured, captured_cargo = _capture_defeated_unit(game, survivor, dead, rng)
    if captured_cargo and replay is not None:
        replay = replace(replay, captured_ship=dead.id)
    if game.diplomacy.experimental and dead.owner > 0 and survivor.owner > 0:
        losses = unit_strength(game, dead) + sum(unit_strength(game, unit) for unit in captured_cargo)
        game = remember_losses(game, dead.owner, survivor.owner, forces=losses)
    game, removal = remove_units_state(game, (dead, *captured_cargo))
    return game, CombatResult(outcome, rounds, fired, hit, promotion, removal, wars, captured, age_started,
                        attacker_state=attacker, defender_state=defender, replay=replay, captured_ship=bool(captured_cargo))
