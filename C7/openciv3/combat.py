"""Direct combat rounds, defensive bombard, retreat, and victory effects."""
from dataclasses import dataclass
from enum import Enum, auto
from random import Random

from .combat_strength import CombatRole, combat_strength
from .diplomacy_actions import WarDeclaration, honor_mutual_protection
from .game_state import GameState
from strategy.grid import axis_delta
from .unit_lifecycle import RemovalResult, remove_unit
from .unit_movement import MoveStatus, move_unit
from .unit_rules import UnitAbility
from .units import Unit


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

    @property
    def promoted(self) -> int | None:
        return None if self.promotion is None else self.promotion.unit_id


def retreat_chance(game: GameState, unit: Unit, opponent: Unit) -> float:
    rules = game.scenario.rules
    if rules.units[unit.prototype].movement <= 1 or rules.units[opponent.prototype].movement > 1:
        return 0.0
    return rules.experience_levels[unit.experience].retreat_bonus / 100


def promote(game: GameState, unit: Unit) -> bool:
    if unit.experience + 1 >= len(game.scenario.rules.experience_levels):
        return False
    unit.experience += 1
    unit.hit_points += 1
    return True


def roll_promotion(game: GameState, unit: Unit, opponent: Unit, rng: Random) -> Promotion | None:
    if unit.owner == 0:
        return None
    chance = game.scenario.rules.experience_levels[unit.experience].promotion_chance
    if chance is None:
        # Conquests BIQ experience records have no promotion probability.
        chances = (0.5, 0.25, 0.125, 0.0)
        chance = chances[unit.experience] if unit.experience < len(chances) else 0.0
    if opponent.owner == 0:
        chance /= 2
    if 'Militaristic' in game.scenario.civilizations[unit.owner].traits:
        chance *= 2
    if rng.random() >= chance or not promote(game, unit):
        return None
    rank = game.scenario.rules.experience_levels[unit.experience].name
    return Promotion(unit.id, unit.owner, unit.name, rank)


def _capture_defeated_unit(game: GameState, victor: Unit, defeated: Unit, rng: Random) -> int | None:
    rules = game.scenario.rules
    result = rules.units[victor.prototype].enslave_result
    if not 0 <= result < len(rules.units) or rng.random() >= 1 / 3:
        return None
    kind = rules.units[result]
    experience = rules.global_rules[0].default_unit_experience if rules.global_rules else 0
    unit_id = game.allocate_unit_id()
    game.units.append(Unit(unit_id, result, victor.owner, defeated.nationality, kind.name,
                           victor.x, victor.y, victor.x, victor.y, experience,
                           rules.experience_levels[experience].base_hit_points + kind.hp_bonus, 0.0))
    return unit_id


def fight(game: GameState, attacker: Unit, defender: Unit, *, rng: Random) -> CombatResult:
    """Resolve an adjacent battle; movement cost and advancing belong to the caller.

    A defending retreat counts only after the unit actually moves. This avoids
    the legacy success result when its movement was exhausted or blocked.
    """
    impossible = CombatResult(CombatOutcome.IMPOSSIBLE)
    if not any(unit.id == attacker.id for unit in game.units) or not any(unit.id == defender.id for unit in game.units):
        return impossible
    rules = game.scenario.rules
    attack_kind, defense_kind = rules.units[attacker.prototype], rules.units[defender.prototype]
    origin = game.world.tile_at(attacker.x, attacker.y)
    target = game.world.tile_at(defender.x, defender.y)
    if (origin is None or target is None or target not in game.world.neighbors(origin)
            or attacker.hit_points <= 0 or defender.hit_points <= 0 or attack_kind.attack <= 0
            or defender.transported_by is not None or attack_kind.domain != defense_kind.domain
            or not game.diplomacy.at_war(attacker.owner, defender.owner)):
        return impossible
    attack = combat_strength(game, attacker, CombatRole.ATTACK)
    defense = combat_strength(game, defender, CombatRole.DEFENSE, attack_from=origin)
    if attack + defense <= 0:
        return impossible
    wars = honor_mutual_protection(game, attacker.owner, defender.owner, (target.x, target.y), rng=rng)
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
    retreat_eligible = defender.hit_points > 1 and not any(
        (city.x, city.y) == (defender.x, defender.y) for city in game.cities)
    rounds = 0
    outcome = CombatOutcome.DEFENDER_KILLED
    dead, survivor = defender, attacker
    while True:
        rounds += 1
        if rng.random() < odds:
            if retreat_eligible and defender.hit_points == 1 and rng.random() < retreat_chance(game, defender, attacker):
                dx = axis_delta(target.x, origin.x, game.world.width, game.world.wrap_x)
                dy = axis_delta(target.y, origin.y, game.world.height, game.world.wrap_y)
                destination = game.world.tile_at(target.x + dx, target.y + dy)
                if move_unit(game, defender, destination).status == MoveStatus.MOVED:
                    return CombatResult(CombatOutcome.DEFENDER_RETREATED, rounds, fired, hit, protection_wars=wars,
                                    attacker_state=attacker, defender_state=defender)
            defender.hit_points -= 1
            if defender.hit_points <= 0:
                outcome = CombatOutcome.DEFENDER_KILLED
                dead, survivor = defender, attacker
                break
        else:
            if attacker.hit_points == 1 and rng.random() < retreat_chance(game, attacker, defender):
                return CombatResult(CombatOutcome.ATTACKER_RETREATED, rounds, fired, hit, protection_wars=wars,
                                    attacker_state=attacker, defender_state=defender)
            attacker.hit_points -= 1
            if attacker.hit_points <= 0:
                outcome = CombatOutcome.ATTACKER_KILLED
                dead, survivor = attacker, defender
                break
    promotion = roll_promotion(game, survivor, dead, rng)
    scoring = game.scenario.victory_point_rules
    if scoring is not None and survivor.owner and not game.game_over:
        game.players[survivor.owner].victory_points += (
            scoring.unit * max(0, game.scenario.rules.units[dead.prototype].shield_cost) // 10)
    rules = game.scenario.rules
    player = game.players[survivor.owner]
    age_started = None
    if (not game.game_over and not player.barbarian and not game.players[dead.owner].barbarian
            and player.golden_age_turns is None
            and rules.units[survivor.prototype].abilities & UnitAbility.STARTS_GOLDEN_AGE
            and rules.global_rules and rules.global_rules[0].golden_age_duration > 0):
        player.golden_age_turns = rules.global_rules[0].golden_age_duration
        age_started = survivor.owner
    captured = _capture_defeated_unit(game, survivor, dead, rng)
    removal = remove_unit(game, dead)
    return CombatResult(outcome, rounds, fired, hit, promotion, removal, wars, captured, age_started,
                        attacker_state=attacker, defender_state=defender)
