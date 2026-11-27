"""Target selection for offensive bombardment in the game simulation."""
from dataclasses import dataclass, replace
from random import Random
from enum import Enum

from .building_rules import BuildingEffect
from .cities import City
from .citizen_moods import recalculate_all_moods
from .combat import Promotion, roll_promotion
from .combat_strength import CombatRole, combat_strength
from .diplomacy_actions import WarDeclaration, honor_mutual_protection
from .game_state import GameState
from strategy.grid import distance
from .unit_entry import can_carry
from .unit_rules import UnitAbility, UnitDomain, UnitOrder
from .unit_lifecycle import RemovalResult, remove_unit
from .units import Unit
from .visibility import update_visibility
from .world import Overlay, Tile

_IMPROVEMENTS = (Overlay.ROAD | Overlay.RAILROAD | Overlay.MINE | Overlay.IRRIGATION
                 | Overlay.FORTRESS | Overlay.BARRICADE | Overlay.AIRFIELD
                 | Overlay.RADAR_TOWER | Overlay.OUTPOST)


def damage_improvement(game: GameState, tile: Tile, improvement: Overlay) -> None:
    downgrade = {Overlay.RAILROAD: Overlay.ROAD, Overlay.BARRICADE: Overlay.FORTRESS}
    overlays = (tile.overlays & ~improvement) | downgrade.get(improvement, Overlay(0))
    installation = overlays & (Overlay.AIRFIELD | Overlay.RADAR_TOWER | Overlay.OUTPOST)
    revised = replace(tile, overlays=overlays, installation_owner=tile.installation_owner if installation else None)
    game.world = replace(game.world, tiles=tuple(revised if (item.x, item.y) == (tile.x, tile.y) else item for item in game.world.tiles))
    game.scenario.world = game.world
    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules, game.ownership, game.visibility)


class BombardKind(Enum):
    UNIT = 'unit'
    CITY = 'city'
    IMPROVEMENT = 'improvement'


@dataclass(frozen=True)
class BombardTarget:
    kind: BombardKind
    point: tuple[int, int]
    unit_id: int | None = None


def can_bombard(game: GameState, unit: Unit) -> bool:
    prototype = game.scenario.rules.units[unit.prototype]
    if prototype.bombardment_range <= 0 or unit.movement_remaining <= 0:
        return False
    if unit.transported_by is None:
        return True
    if prototype.domain != UnitDomain.AIR or not prototype.orders & UnitOrder.BOMBING:
        return False
    return any(other.id == unit.transported_by and other.owner == unit.owner
               and other.hit_points > 0 and (other.x, other.y) == (unit.x, unit.y)
               and can_carry(game.scenario.rules.units[other.prototype], prototype)
               for other in game.units)


def bombard_target(game: GameState, unit: Unit, tile: Tile, *, require_war: bool = False) -> BombardTarget | None:
    prototype = game.scenario.rules.units[unit.prototype]
    point = (tile.x, tile.y)
    source = game.world.tile_at(unit.x, unit.y)
    if (source is None or point == (unit.x, unit.y)
            or distance(game.world, source, tile) > prototype.bombardment_range):
        return None
    if point not in game.visibility[unit.owner].visible:
        return None

    def eligible(owner: int) -> bool:
        if owner == unit.owner:
            return False
        if require_war:
            return game.diplomacy.at_war(unit.owner, owner)
        return not game.diplomacy.locked_peace(unit.owner, owner)

    city = next((c for c in game.cities if (c.x, c.y) == point), None)
    if city is not None and not eligible(city.owner):
        return None
    lethal_flag = UnitAbility.LETHAL_SEA_BOMBARDMENT if tile.overlay_terrain >= 11 else UnitAbility.LETHAL_LAND_BOMBARDMENT
    lethal = bool(prototype.abilities & lethal_flag)
    targets = [other for other in game.units
               if (other.x, other.y) == point and other.transported_by is None
               and eligible(other.owner)
               and game.scenario.rules.units[other.prototype].defense > 0
               and other.hit_points > (0 if lethal else 1)]
    if targets:
        target = max(targets, key=lambda other: combat_strength(game, other, CombatRole.DEFENSE) * other.hit_points)
        return BombardTarget(BombardKind.UNIT, point, target.id)
    owner_city = game.ownership.get(point)
    territory = next((c.owner for c in game.cities if c.id == owner_city), None)
    if tile.overlays & _IMPROVEMENTS and (
            (territory is None and not require_war) or (territory is not None and eligible(territory))):
        return BombardTarget(BombardKind.IMPROVEMENT, point)
    return BombardTarget(BombardKind.CITY, point) if city is not None else None


@dataclass(frozen=True)
class BombardResult:
    hits: int
    description: str
    promotion: Promotion | None = None
    removal: RemovalResult | None = None
    protection_wars: tuple[WarDeclaration, ...] = ()


def fire_bombardment(game: GameState, unit: Unit, tile: Tile, rng: Random, *, require_war: bool = False) -> BombardResult:
    target = bombard_target(game, unit, tile, require_war=require_war)
    if target is None or not can_bombard(game, unit):
        raise ValueError('This unit cannot bombard that tile')
    city = next((item for item in game.cities if (item.x, item.y) == target.point), None)
    defender = next((item for item in game.units if item.id == target.unit_id), None)
    territory = next((item for item in game.cities if item.id == game.ownership.get(target.point)), None)
    opponent = (defender.owner if defender is not None else city.owner if city is not None
                else territory.owner if territory is not None else unit.owner)
    if opponent != unit.owner and not game.diplomacy.at_war(unit.owner, opponent):
        raise ValueError('Declare war before bombarding this target')
    strength = combat_strength(game, unit, CombatRole.BOMBARD)
    if strength <= 0:
        raise ValueError('This unit has no bombardment strength')
    wars = honor_mutual_protection(game, unit.owner, opponent, target.point, rng=rng)
    return replace(_resolve_bombardment(game, unit, tile, city, defender, strength, rng), protection_wars=wars)


def _resolve_bombardment(game: GameState, unit: Unit, tile: Tile, city: City | None,
                         defender: Unit | None, strength: float, rng: Random) -> BombardResult:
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
    if city is not None and city.size <= limits.maximum_level1_city_size:
        walls = next((building for building in city.buildings
                      if rules.buildings[building.building].is_wall and rules.buildings[building.building].bombard_defense > 0
                      and not rules.buildings[building.building].effects & BuildingEffect.CENTER_OF_EMPIRE), None)
        if walls is not None:
            wall = rules.buildings[walls.building]
            if not hit(wall.bombard_defense):
                return BombardResult(0, 'Bombardment missed')
            city.buildings.remove(walls)
            city.walls = any(rules.buildings[item.building].is_wall for item in city.buildings)
            recalculate_all_moods(game, enter_disorder=None)
            return BombardResult(1, f'{city.name} lost {wall.name}')
    if defender is not None:
        defense = combat_strength(game, defender, CombatRole.BOMBARD_DEFENSE)
        lethal_flag = (UnitAbility.LETHAL_SEA_BOMBARDMENT if tile.overlay_terrain >= 11
                       else UnitAbility.LETHAL_LAND_BOMBARDMENT)
        minimum = 0 if prototype.abilities & lethal_flag else 1
        hits = 0
        for _ in range(prototype.rate_of_fire):
            if defender.hit_points <= minimum:
                break
            if hit(defense):
                defender.hit_points -= 1
                hits += 1
        promotion = None
        removal = None
        if defender.hit_points == 0:
            promotion = roll_promotion(game, unit, defender, rng)
            removal = remove_unit(game, defender)
            game.visibility = update_visibility(game.world, game.cities, game.units, rules, game.ownership, game.visibility)
        return BombardResult(hits, f'{defender.name} took {hits} damage' if hits else 'Bombardment missed',
                             promotion, removal)
    if city is not None:
        buildings = [building for building in city.buildings
                     if not rules.buildings[building.building].effects & BuildingEffect.CENTER_OF_EMPIRE]
        if rng.random() <= 0.5 and buildings:
            if hit(limits.building_defensive_bonus):
                building = rng.choice(buildings)
                city.buildings.remove(building)
                if rules.buildings[building.building].is_wall:
                    city.walls = any(rules.buildings[item.building].is_wall for item in city.buildings)
                recalculate_all_moods(game, enter_disorder=None)
                return BombardResult(1, f'{city.name} lost {rules.buildings[building.building].name}')
        elif city.size > 1 and hit(limits.citizen_defensive_bonus):
            city.residents.pop(rng.randrange(city.size))
            recalculate_all_moods(game, enter_disorder=None)
            return BombardResult(1, f'{city.name} lost one resident')
        return BombardResult(0, 'Bombardment caused no damage')
    improvements = [flag for flag in Overlay if flag & _IMPROVEMENTS and tile.overlays & flag]
    if not improvements:
        return BombardResult(0, 'Bombardment caused no damage')
    improvement = rng.choice(improvements)
    if not hit(3):
        return BombardResult(0, 'Bombardment missed')
    damage_improvement(game, tile, improvement)
    return BombardResult(1, f'Destroyed {(improvement.name or "improvement").lower().replace("_", " ")}')
