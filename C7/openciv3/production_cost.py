"""Shield costs with civilization and difficulty adjustments."""
from typing import TYPE_CHECKING

from .binary import single_precision
from .building_rules import Building, BuildingEffect, TRAIT_FLAGS
from .scenario_model import Difficulty
from .unit_rules import UnitPrototype

if TYPE_CHECKING:
    from .cities import City
    from .game_state import GameState


def cost_factor(human: bool, difficulty: Difficulty) -> float:
    if human:
        return 1.0
    if difficulty.human_cost_factor <= 0 or difficulty.ai_cost_factor < 0:
        raise ValueError('Invalid difficulty production cost factor')
    return single_precision(single_precision(difficulty.ai_cost_factor) / single_precision(difficulty.human_cost_factor))


def unit_cost(unit: UnitPrototype, human: bool, difficulty: Difficulty) -> int:
    return int(single_precision(single_precision(unit.shield_cost) * cost_factor(human, difficulty)))


def city_unit_cost(game: 'GameState', city: 'City', unit: UnitPrototype) -> int:
    difficulty = game.scenario.difficulties[game.difficulty]
    return unit_cost(unit, game.is_human_controlled(game.players[city.owner]), difficulty)


def building_cost(building: Building, human: bool, difficulty: Difficulty,
                  traits: tuple[str, ...], city_count: int, optimal_cities: int,
                  *, trait_discount: float = 0.5) -> int:
    has_matching_trait = any(building.effects & TRAIT_FLAGS[item] for item in traits if item in TRAIT_FLAGS)
    adjustment = single_precision(trait_discount) if has_matching_trait else 1.0
    if building.effects & BuildingEffect.CENTER_OF_EMPIRE:
        if optimal_cities <= 0:
            raise ValueError('Palace production cost requires a positive optimal city count')
        adjustment = single_precision(adjustment * min(10, max(3, 6 * city_count // optimal_cities)))
    scaled_cost = single_precision(single_precision(building.cost * 10) * cost_factor(human, difficulty))
    return round(single_precision(scaled_cost * adjustment))


def city_building_cost(game: 'GameState', city: 'City', building: Building) -> int:
    scenario = game.scenario
    rules = scenario.rules.global_rules
    discount = rules[0].building_discount_for_civ_traits if rules else 0.5
    size = scenario.world_size
    return building_cost(
        building, game.is_human_controlled(game.players[city.owner]), scenario.difficulties[game.difficulty],
        scenario.civilizations[city.owner].traits, sum(other.owner == city.owner for other in game.cities),
        size.optimal_cities if size is not None else 0, trait_discount=discount,
    )
