"""Shield costs with civilization and difficulty adjustments."""
from typing import TYPE_CHECKING

from .building_rules import Building, BuildingEffect
from .scenario_model import Difficulty
from .unit_rules import UnitPrototype

if TYPE_CHECKING:
    from .cities import City
    from .game_state import GameState

TRAIT_FLAGS = {'Militaristic': BuildingEffect.MILITARISTIC, 'Commercial': BuildingEffect.COMMERCIAL,
               'Expansionist': BuildingEffect.EXPANSIONIST, 'Scientific': BuildingEffect.SCIENTIFIC,
               'Religious': BuildingEffect.RELIGIOUS, 'Industrious': BuildingEffect.INDUSTRIOUS,
               'Agricultural': BuildingEffect.AGRICULTURAL, 'Seafaring': BuildingEffect.SEAFARING}


def cost_factor(human: bool, difficulty: Difficulty) -> float:
    if human:
        return 1.0
    if difficulty.human_cost_factor <= 0 or difficulty.ai_cost_factor < 0:
        raise ValueError('Invalid difficulty production cost factor')
    return difficulty.ai_cost_factor / difficulty.human_cost_factor


def unit_cost(unit: UnitPrototype, human: bool, difficulty: Difficulty) -> int:
    return int(unit.shield_cost * cost_factor(human, difficulty))


def building_cost(building: Building, human: bool, difficulty: Difficulty,
                  traits: tuple[str, ...], city_count: int, optimal_cities: int,
                  *, trait_discount: float = 0.5) -> int:
    has_matching_trait = any(building.effects & TRAIT_FLAGS[trait] for trait in traits if trait in TRAIT_FLAGS)
    adjustment = trait_discount if has_matching_trait else 1.0
    if building.effects & BuildingEffect.CENTER_OF_EMPIRE:
        if optimal_cities <= 0:
            raise ValueError('Palace production cost requires a positive optimal city count')
        adjustment *= min(10, max(3, 6 * city_count // optimal_cities))
    return round(building.cost * 10 * cost_factor(human, difficulty) * adjustment)


def city_building_cost(game: 'GameState', city: 'City', building: Building) -> int:
    scenario = game.scenario
    rules = scenario.rules.global_rules
    discount = rules[0].building_discount_for_civ_traits if rules else 0.5
    size = scenario.world_size
    return building_cost(
        building, game.players[city.owner].human, scenario.difficulties[game.difficulty],
        scenario.civilizations[city.owner].traits, sum(other.owner == city.owner for other in game.cities),
        size.optimal_cities if size is not None else 0, trait_discount=discount,
    )
