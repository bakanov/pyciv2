"""Combat strength and defender selection, without damage rolls or animations."""
from dataclasses import dataclass
from enum import Enum, auto

from .building_effects import effective_buildings
from .building_rules import BuildingEffect
from .game_state import GameState
from strategy.grid import ring
from .hydrology import river_edges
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
    # Both use the holdings layer: an upgraded barricade replaces its fortress.
    if location.overlays & Overlay.BARRICADE:
        result.append(StrengthBonus('Barricade',improvements.barricade))
    elif location.overlays & Overlay.FORTRESS:
        result.append(StrengthBonus('Fortress',improvements.fortress))
    for flag, description, amount in global_rules.extra_improvement_defenses:
        if location.overlays & flag:
            result.append(StrengthBonus(description, amount))
    if attack_from is not None:
        # Preserve legacy behavior for defense roles, including bombard defense.
        # Defender selection omits this directional bonus, as in the C# engine.
        for index, (dx,dy) in enumerate(DIRECTIONS):
            if game.world.tile_at(location.x+dx,location.y+dy) == attack_from and river_edges(game.world,location) & (1<<index):
                result.append(StrengthBonus('Behind river',global_rules.river_defensive_bonus / 100))
                break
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


def combat_strength(game: GameState, unit: Unit, role: CombatRole, *,
                    attack_from: Tile | None = None,
                    improvements: ImprovementDefense | None = None) -> float:
    kind = game.scenario.rules.units[unit.prototype]
    base = kind.defense if role.defending else kind.attack if role == CombatRole.ATTACK else kind.bombard_strength
    multiplier = max(0.0,1.0 + sum(bonus.amount for bonus in strength_bonuses(
        game,unit,role,attack_from=attack_from,improvements=improvements)))
    return base * multiplier


def top_defender(game: GameState, attacker: Unit, tile: Tile, *,
                 improvements: ImprovementDefense | None = None) -> Unit | None:
    """Prefer hostile matching-domain units, then defense times HP; stable ties."""
    domain = game.scenario.rules.units[attacker.prototype].domain
    candidates = [unit for unit in game.units if (unit.x,unit.y) == (tile.x,tile.y)
                  and unit.id != attacker.id and unit.transported_by is None and unit.hit_points > 0
                  and game.scenario.rules.units[unit.prototype].domain == domain]
    return max(candidates,key=lambda unit: (
        game.diplomacy.at_war(attacker.owner,unit.owner),
        combat_strength(game,unit,CombatRole.DEFENSE,improvements=improvements) * unit.hit_points),default=None)
