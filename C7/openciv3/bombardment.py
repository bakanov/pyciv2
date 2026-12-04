"""Target selection for offensive bombardment in the game simulation."""
from dataclasses import dataclass, replace
from random import Random
from enum import Enum

from .building_rules import BuildingEffect
from .cities import City, CityBuilding
from .citizen_moods import recalculate_all_moods_state
from .combat import Promotion, _roll_promotion
from .combat_strength import CombatRole, combat_strength
from .diplomacy_actions import WarDeclaration, honor_mutual_protection_state
from .game_state import GameState
from .hydrology import is_water
from strategy.grid_geometry import distance
from .unit_animation import CombatReplay, facing_toward, record_combat
from .unit_entry import can_carry
from .unit_rules import UnitAbility, UnitDomain, UnitOrder
from .unit_lifecycle import RemovalResult, remove_unit_state
from .war_history import remember_losses, unit_strength
from .unit_movement import store_moved_unit
from .units import Unit
from .victory import score_unit_defeat_state
from .visibility import update_visibility
from .world import IMPROVEMENT_UPGRADES, Overlay, Tile

_IMPROVEMENTS = (Overlay.ROAD | Overlay.RAILROAD | Overlay.MINE | Overlay.IRRIGATION
                 | Overlay.FORTRESS | Overlay.BARRICADE | Overlay.AIRFIELD
                 | Overlay.RADAR_TOWER | Overlay.OUTPOST)


def damage_improvement(game: GameState, tile: Tile, improvement: Overlay) -> None:
    damage_improvement_state(game, tile, improvement)


def damage_improvement_state(game: GameState, tile: Tile, improvement: Overlay) -> GameState:
    overlays = (tile.overlays & ~improvement) | IMPROVEMENT_UPGRADES.get(improvement, Overlay(0))
    installation = overlays & (Overlay.AIRFIELD | Overlay.RADAR_TOWER | Overlay.OUTPOST)
    revised = replace(tile, overlays=overlays, installation_owner=tile.installation_owner if installation else None)
    game.world = replace(game.world, tiles=tuple(revised if (item.x, item.y) == (tile.x, tile.y) else item for item in game.world.tiles))
    game.scenario.world = game.world
    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules, game.ownership, game.visibility)
    return game


class BombardKind(Enum):
    UNIT = 'unit'
    CITY = 'city'
    IMPROVEMENT = 'improvement'


@dataclass(frozen=True)
class BombardTarget:
    kind: BombardKind
    point: tuple[int, int]
    opponent: int
    unit_id: int | None = None


def can_bombard(game: GameState, unit: Unit) -> bool:
    prototype = game.scenario.rules.units[unit.prototype]
    if prototype.bombard_strength <= 0 or prototype.bombardment_range <= 0 or unit.movement_remaining <= 0:
        return False
    if unit.transported_by is None:
        return True
    if prototype.domain != UnitDomain.AIR or not prototype.orders & UnitOrder.BOMBING:
        return False
    return any(other.id == unit.transported_by and other.owner == unit.owner
               and other.hit_points > 0 and (other.x, other.y) == (unit.x, unit.y)
               and can_carry(game.scenario.rules.units[other.prototype], prototype)
               for other in game.units)


def _bombardable_wall(game: GameState, city: City) -> CityBuilding | None:
    rules = game.scenario.rules
    # Existing walls remain bombardment targets after the town grows.
    return next((item for item in city.buildings
                 if rules.buildings[item.building].is_wall
                 and rules.buildings[item.building].bombard_defense > 0
                 and not rules.buildings[item.building].effects & BuildingEffect.CENTER_OF_EMPIRE), None)


def bombard_target(game: GameState, unit: Unit, tile: Tile, *, require_war: bool = False,
                   check_range: bool = True) -> BombardTarget | None:
    """Apply target rules independently of range when evaluating a future air base."""
    prototype = game.scenario.rules.units[unit.prototype]
    point = (tile.x, tile.y)
    source = game.world.tile_at(unit.x, unit.y)
    if (prototype.bombard_strength <= 0 or source is None or point == (unit.x, unit.y)
            or (check_range and distance(game.world, source, tile) > prototype.bombardment_range)):
        return None
    knowledge = game.visibility[unit.owner]
    in_sight = point in knowledge.visible
    if not in_sight and point not in knowledge.known:
        return None
    city = next((c for c in game.cities if (c.x, c.y) == point), None)
    # Explored cities are marked on the map even outside active sight.
    if city is None and not in_sight:
        return None

    def eligible(owner: int) -> bool:
        return (owner != unit.owner and not game.diplomacy.locked_peace(unit.owner, owner)
                and (not require_war or game.diplomacy.at_war(unit.owner, owner)))

    if city is not None and not eligible(city.owner):
        return None
    if city is not None and _bombardable_wall(game, city) is not None:
        return BombardTarget(BombardKind.CITY, point, city.owner)
    lethal_flag = UnitAbility.LETHAL_SEA_BOMBARDMENT if is_water(tile) else UnitAbility.LETHAL_LAND_BOMBARDMENT
    lethal = bool(prototype.abilities & lethal_flag)
    targets = [other for other in game.units
               if (other.x, other.y) == point and other.transported_by is None
               and eligible(other.owner)
               and ((kind := game.scenario.rules.units[other.prototype]).attack > 0 or kind.defense > 0)
               and other.hit_points > (0 if lethal else 1)]
    if targets:
        target = max(targets, key=lambda other: (game.diplomacy.at_war(unit.owner, other.owner),
                                                combat_strength(game, other, CombatRole.DEFENSE) * other.hit_points))
        return BombardTarget(BombardKind.UNIT, point, target.owner, target.id)
    if city is not None:
        return BombardTarget(BombardKind.CITY, point, city.owner)
    owner_city = game.ownership.get(point)
    territory = next((c.owner for c in game.cities if c.id == owner_city), None)
    if tile.overlays & _IMPROVEMENTS:
        if territory in (None, unit.owner):
            if not require_war:
                return BombardTarget(BombardKind.IMPROVEMENT, point, unit.owner)
        elif eligible(territory):
            return BombardTarget(BombardKind.IMPROVEMENT, point, territory)
    return None


@dataclass(frozen=True)
class BombardResult:
    hits: int
    description: str
    promotion: Promotion | None = None
    removal: RemovalResult | None = None
    protection_wars: tuple[WarDeclaration, ...] = ()
    replay: CombatReplay | None = None


def fire_bombardment(game: GameState, unit: Unit, tile: Tile, rng: Random, *, require_war: bool = False) -> BombardResult:
    _, result = fire_bombardment_state(game, unit, tile, rng, require_war=require_war)
    return result


def fire_bombardment_state(
    game: GameState, unit: Unit, tile: Tile, rng: Random, *, require_war: bool = False,
) -> tuple[GameState, BombardResult]:
    target = bombard_target(game, unit, tile, require_war=require_war)
    if target is None or not can_bombard(game, unit):
        raise ValueError('This unit cannot bombard that tile')
    city = next((item for item in game.cities if (item.x, item.y) == target.point), None)
    defender = next((item for item in game.units if item.id == target.unit_id), None)
    opponent = target.opponent
    if opponent != unit.owner and not game.diplomacy.at_war(unit.owner, opponent):
        raise ValueError('Declare war before bombarding this target')
    strength = combat_strength(game, unit, CombatRole.BOMBARD)
    if strength <= 0:
        raise ValueError('This unit has no bombardment strength')
    unit.facing_override = facing_toward(game.world, (unit.x, unit.y), target.point)
    replay = record_combat(game, unit, defender, target.point, ranged=True)
    game, wars = honor_mutual_protection_state(game, unit.owner, opponent, target.point, rng=rng)
    game, unit, defender_hp, result = _resolve_bombardment_state(game, unit, tile, city, defender, strength, rng)
    game = store_moved_unit(game, unit)
    if game.scenario.rules.units[unit.prototype].abilities & UnitAbility.CRUISE_MISSILE:
        game, _ = remove_unit_state(game, unit)
        result = replace(result, description=f'{result.description} · {unit.name} expended')
    if replay is not None:
        replay = replace(replay, health_after_rounds=((unit.hit_points, defender_hp),),
                         impact_hits=result.hits,
                         promoted_unit=replace(unit) if result.promotion is not None else None)
    return game, replace(result, protection_wars=wars, replay=replay)


def _refresh_damaged_city(game: GameState, city: City) -> GameState:
    index = next(index for index, current in enumerate(game.cities) if current.id == city.id)
    game.cities[index] = city
    return recalculate_all_moods_state(game)


def _resolve_bombardment_state(
    game: GameState, unit: Unit, tile: Tile, city: City | None, defender: Unit | None, strength: float, rng: Random,
) -> tuple[GameState, Unit, int, BombardResult]:
    rules = game.scenario.rules
    prototype = rules.units[unit.prototype]
    if prototype.domain == UnitDomain.AIR and prototype.orders & UnitOrder.BOMBING:
        unit.movement_remaining = 0.0
    else:
        unit.movement_remaining = max(0.0, unit.movement_remaining - 1)
    unit.fortified = unit.transported_by is not None
    unit.goto_destination = None

    def hit(defense: float) -> bool:
        return rng.random() < strength / (strength + max(0.0, defense))

    limits = rules.global_rules[0]
    defender_hp = defender.hit_points if defender is not None else 0
    if city is not None:
        walls = _bombardable_wall(game, city)
        if walls is not None:
            wall = rules.buildings[walls.building]
            if not hit(wall.bombard_defense):
                return game, unit, defender_hp, BombardResult(0, 'Bombardment missed')
            city.buildings.remove(walls)
            city.walls = any(rules.buildings[item.building].is_wall for item in city.buildings)
            game = _refresh_damaged_city(game, city)
            return game, unit, defender_hp, BombardResult(1, f'{city.name} lost {wall.name}')
    if defender is not None:
        source = game.world.tile_at(unit.x, unit.y)
        defense = combat_strength(game, defender, CombatRole.BOMBARD_DEFENSE, attack_from=source)
        lethal_flag = (UnitAbility.LETHAL_SEA_BOMBARDMENT if is_water(tile)
                       else UnitAbility.LETHAL_LAND_BOMBARDMENT)
        minimum = 0 if prototype.abilities & lethal_flag else 1
        hits = 0
        for _ in range(prototype.rate_of_fire):
            if defender.hit_points <= minimum:
                break
            if hit(defense):
                defender.hit_points -= 1
                hits += 1
        if defender.hit_points == 0:
            promotion: Promotion | None = None
            if not prototype.abilities & UnitAbility.CRUISE_MISSILE:
                unit, promotion = _roll_promotion(game, unit, defender, rng)
            game = score_unit_defeat_state(game, unit.owner, defender.prototype)
            if game.diplomacy.experimental and defender.owner > 0 and unit.owner > 0:
                game = remember_losses(game, defender.owner, unit.owner, forces=unit_strength(game, defender))
            game, removal = remove_unit_state(game, defender)
            return game, unit, 0, BombardResult(hits, f'{defender.name} destroyed', promotion, removal)
        game = store_moved_unit(game, defender)
        return game, unit, defender.hit_points, BombardResult(
            hits, f'{defender.name} took {hits} damage' if hits else 'Bombardment missed')
    if city is not None:
        buildings = [building for building in city.buildings
                     if not rules.buildings[building.building].effects & BuildingEffect.CENTER_OF_EMPIRE]
        if rng.random() <= 0.5 and buildings:
            if hit(limits.building_defensive_bonus):
                building = rng.choice(buildings)
                city.buildings.remove(building)
                if rules.buildings[building.building].is_wall:
                    city.walls = any(rules.buildings[item.building].is_wall for item in city.buildings)
                game = _refresh_damaged_city(game, city)
                return game, unit, defender_hp, BombardResult(1, f'{city.name} lost {rules.buildings[building.building].name}')
        elif city.size > 1 and hit(limits.citizen_defensive_bonus):
            city.residents.pop(rng.randrange(city.size))
            game = _refresh_damaged_city(game, city)
            return game, unit, defender_hp, BombardResult(1, f'{city.name} lost one resident')
        return game, unit, defender_hp, BombardResult(0, 'Bombardment caused no damage')
    target_flags = tile.active_overlays & _IMPROVEMENTS
    improvements = [flag for flag in Overlay if target_flags & flag]
    if not improvements:
        return game, unit, defender_hp, BombardResult(0, 'Bombardment caused no damage')
    improvement = rng.choice(improvements)
    if not hit(3):
        return game, unit, defender_hp, BombardResult(0, 'Bombardment missed')
    game = damage_improvement_state(game, tile, improvement)
    return game, unit, defender_hp, BombardResult(1, f'Destroyed {(improvement.name or "improvement").lower().replace("_", " ")}')
