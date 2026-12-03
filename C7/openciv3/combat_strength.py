"""Combat strength and defender selection, without damage rolls or animations."""
from dataclasses import dataclass
from enum import Enum, auto
from math import atan2, pi

from .building_effects import effective_buildings
from .building_rules import BuildingEffect
from .game_state import GameState
from strategy.grid_geometry import axis_delta
from .world_grid import ring
from .hydrology import river_edges
from .treasure import is_treasure
from .unit_entry import can_attack_unit
from .units import Unit
from .visibility import DIRECTIONS
from .world import Overlay, Tile


class CombatRole(Enum):
    ATTACK = auto()
    DEFENSE = auto()
    BOMBARD = auto()
    BOMBARD_DEFENSE = auto()
    DEFENSIVE_BOMBARD = auto()
    DEFENSIVE_BOMBARD_DEFENSE = auto()

    @property
    def defending(self) -> bool:
        return self in (self.DEFENSE, self.BOMBARD_DEFENSE, self.DEFENSIVE_BOMBARD_DEFENSE)


@dataclass(frozen=True)
class StrengthBonus:
    description: str
    amount: float


@dataclass(frozen=True)
class ImprovementDefense:
    fortress: float = 0.5
    barricade: float = 1.0


def strength_bonuses(game: GameState, unit: Unit, role: CombatRole, *,
                     attack_from: Tile | None = None,
                     improvements: ImprovementDefense | None = None) -> tuple[StrengthBonus, ...]:
    if not role.defending and role != CombatRole.ATTACK:
        return ()
    rules = game.scenario.rules
    global_rules = rules.global_rules[0]
    if improvements is None:
        improvements = ImprovementDefense(global_rules.fortress_defense, global_rules.barricade_defense)
    location = game.world.tile_at(unit.x, unit.y)
    if location is None:
        raise ValueError('Unit is outside the map')
    result: list[StrengthBonus] = []
    if role in (CombatRole.ATTACK, CombatRole.DEFENSE):
        city_owners = {city.id: city.owner for city in game.cities}
        for radius in range(3):
            for tile in ring(game.world, location, radius):
                if not tile.overlays & Overlay.RADAR_TOWER:
                    continue
                territory = city_owners.get(game.ownership.get((tile.x, tile.y), -1))
                builder = tile.installation_owner if tile.installation_owner is not None else territory
                if builder == unit.owner and territory in (None, unit.owner):
                    result.append(StrengthBonus('Radar tower', 0.25))
                    break
            if result:
                break
    if not role.defending:
        return tuple(result)
    if unit.fortified:
        result.append(StrengthBonus('Fortified',global_rules.fortifications_defensive_bonus / 100))
    terrain = rules.terrains[location.overlay_terrain]
    result.append(StrengthBonus(terrain.name,terrain.defense_bonus / 100))
    overlays = location.active_overlays
    if overlays & Overlay.BARRICADE:
        result.append(StrengthBonus('Barricade',improvements.barricade))
    elif overlays & Overlay.FORTRESS:
        result.append(StrengthBonus('Fortress',improvements.fortress))
    for flag, description, amount in global_rules.extra_improvement_defenses:
        if overlays & flag:
            result.append(StrengthBonus(description, amount))
    if attack_from is not None and (attack_from.x, attack_from.y) != (location.x, location.y):
        # Preserve legacy behavior for defense roles, including bombard defense.
        # Defender selection omits this directional bonus, as in the C# engine.
        world = game.world
        dx = axis_delta(attack_from.x, location.x, world.width, world.wrap_x)
        dy = axis_delta(attack_from.y, location.y, world.height, world.wrap_y)
        direction = round(atan2(dx, -dy) / (pi / 4)) % len(DIRECTIONS)
        if river_edges(world, location) & (1 << direction):
            result.append(StrengthBonus('Behind river', global_rules.river_defensive_bonus / 100))
    city = next((city for city in game.cities if (city.x,city.y) == (unit.x,unit.y)),None)
    if city is not None:
        town = city.size <= global_rules.maximum_level1_city_size
        if city.size > global_rules.maximum_level2_city_size:
            result.append(StrengthBonus('Metropolis',global_rules.metropolis_defense_bonus / 100))
        elif not town:
            result.append(StrengthBonus('City',global_rules.city_defense_bonus / 100))
        else:
            result.append(StrengthBonus('Town',global_rules.town_defense_bonus / 100))
        for item in effective_buildings(city,game.cities,game.players,game.world,rules):
            building = rules.buildings[item.building]
            # BIQ importer marks bombard-defense buildings as town-only walls.
            # Constructed obsolete buildings still defend in the legacy engine.
            if building.defense_bonus > 0 and (town or not building.towns_only):
                result.append(StrengthBonus(building.name,building.defense_bonus / 100))
    return tuple(result)


def _has_combat_bonus_against_barbarians(game: GameState, owner: int) -> bool:
    known = game.players[owner].known_technologies
    buildings = game.scenario.rules.buildings
    for city in game.cities:
        if city.owner != owner:
            continue
        for item in city.buildings:
            building = buildings[item.building]
            if (building.effects & BuildingEffect.DOUBLE_COMBAT_VS_BARBARIANS
                    and building.rendered_obsolete_by not in known):
                return True
    return False


def combat_strength(game: GameState, unit: Unit, role: CombatRole, *,
                    opponent: Unit | None = None, attack_from: Tile | None = None,
                    improvements: ImprovementDefense | None = None) -> float:
    rules = game.scenario.rules
    kind = rules.units[unit.prototype]
    base = kind.defense if role.defending else kind.attack if role == CombatRole.ATTACK else kind.bombard_strength
    if (role in (CombatRole.ATTACK, CombatRole.DEFENSE) and opponent is not None
            and game.players[opponent.owner].barbarian and _has_combat_bonus_against_barbarians(game, unit.owner)):
        base *= 2
    multiplier = max(0.0,1.0 + sum(bonus.amount for bonus in strength_bonuses(
        game,unit,role,attack_from=attack_from,improvements=improvements)))
    return base * multiplier


def top_defender(game: GameState, attacker: Unit, tile: Tile, *,
                 improvements: ImprovementDefense | None = None) -> Unit | None:
    """Prefer hostile matching-domain units, then defense times HP; stable ties."""
    domain = game.scenario.rules.units[attacker.prototype].domain
    candidates = [unit for unit in game.units if (unit.x,unit.y) == (tile.x,tile.y)
                  and unit.id != attacker.id and unit.transported_by is None and unit.hit_points > 0
                  and not is_treasure(game, unit)
                  and game.scenario.rules.units[unit.prototype].domain == domain]
    return max(candidates,key=lambda unit: (
        can_attack_unit(game, attacker, unit),
        combat_strength(game,unit,CombatRole.DEFENSE,opponent=attacker,improvements=improvements) * unit.hit_points),default=None)
