"""End-of-turn food accumulation, growth limits, and starvation."""
from dataclasses import dataclass

from .building_effects import effective_buildings
from .building_rules import BuildingEffect
from .cities import VILLAGE_POPULATION_LIMIT, City, Resident
from .citizen_allocation import allocate_citizens_result
from .city_economy import CityFood, city_food
from .citizen_moods import recalculate_moods_state
from .corruption import corruption_levels
from .game_state import GameState
from .hydrology import Hydrology
from .unit_lifecycle import remove_unit_state
from .unit_rules import UnitOrder
from .units import Unit


def can_grow(game: GameState, city: City, hydro: Hydrology | None = None, *, population: int = 1) -> bool:
    target_size = city.size + population
    if city.is_village:
        return target_size <= VILLAGE_POPULATION_LIMIT
    rules = game.scenario.rules
    limits = rules.global_rules[0]
    if target_size <= limits.maximum_level1_city_size:
        return True
    center = game.world.tile_at(city.x, city.y)
    if center is None:
        raise ValueError('City is outside the map')
    required = BuildingEffect.ALLOWS_CITY_SIZE3
    if target_size <= limits.maximum_level2_city_size:
        hydro = hydro if hydro is not None else Hydrology.from_world(game.world)
        if hydro.fresh_access(game.world, center):
            return True
        required |= BuildingEffect.ALLOWS_CITY_SIZE2
    known = game.players[city.owner].known_technologies
    for item in effective_buildings(city, game.cities, game.players, game.world, rules):
        building = rules.buildings[item.building]
        if building.effects & required and building.rendered_obsolete_by not in known:
            return True
    return False


def _growth_population_gain(game: GameState, city: City, hydro: Hydrology) -> int:
    if not can_grow(game, city, hydro):
        return 0
    buildings = game.scenario.rules.buildings
    known = game.players[city.owner].known_technologies
    growth_wonders = {index for index in game.great_wonders_built
                      if buildings[index].effects & BuildingEffect.DOUBLE_CITY_GROWTH
                      and buildings[index].rendered_obsolete_by not in known}
    if growth_wonders and any(item.building in growth_wonders
                              for source in game.cities if source.owner == city.owner for item in source.buildings):
        if can_grow(game, city, hydro, population=2):
            return 2
    return 1


@dataclass(frozen=True)
class GrowthForecast:
    turns: int | None
    blocked_by_size: bool = False
    population_gain: int = 0


def forecast_growth(game: GameState, city: City, food: CityFood, hydro: Hydrology) -> GrowthForecast:
    """Estimate growth from the current food balance and population limit."""
    if food.surplus < 0:
        return GrowthForecast(-1)
    population = _growth_population_gain(game, city, hydro)
    if population == 0:
        return GrowthForecast(None, blocked_by_size=True)
    turns = 1 if city.food_stored >= food.food_box else food.turns
    return GrowthForecast(turns, population_gain=population if turns is not None else 0)


def can_join_city(game: GameState, unit: Unit, city: City) -> bool:
    prototype = game.scenario.rules.units[unit.prototype]
    return (city.owner == unit.owner and bool(prototype.orders & UnitOrder.JOIN_CITY)
            and unit.transported_by is None and not any(u.transported_by == unit.id for u in game.units)
            and can_grow(game, city, population=max(1, prototype.population_cost)))


def join_city(game: GameState, unit: Unit, city: City) -> None:
    join_city_state(game, unit, city)


def join_city_state(game: GameState, unit: Unit, city: City) -> tuple[GameState, City]:
    city_index = next((index for index, other in enumerate(game.cities) if other.id == city.id), None)
    if ((unit.x, unit.y) != (city.x, city.y) or not can_join_city(game, unit, city)
            or not any(other.id == unit.id for other in game.units) or city_index is None):
        raise ValueError('This unit cannot join a city here')
    rules = game.scenario.rules
    citizen = next((i for i, kind in enumerate(rules.citizens) if kind.default_citizen), None)
    if citizen is None:
        raise ValueError('Joining requires a default citizen type')
    count = max(1, rules.units[unit.prototype].population_cost)
    city.residents.extend(Resident(citizen, unit.nationality, city.id) for _ in range(count))
    game.cities[city_index] = city
    game.cities = allocate_citizens_result(game.scenario, game.cities, game.players, game.ownership, only_city=city.id,
                                          legacy_village_yields=game.legacy_village_yields)
    game, _ = remove_unit_state(game, unit)
    city = game.cities[city_index]
    city, _ = recalculate_moods_state(game, city, corruption_levels(game)[city.id], enter_disorder=None)
    game.cities[city_index] = city
    return game, city


def advance_city_growth(game: GameState, city: City, hydro: Hydrology | None = None) -> int:
    city, change = advance_city_growth_result(game, city, hydro)
    return change


def advance_city_growth_result(game: GameState, city: City, hydro: Hydrology | None = None,
                               *, corruption: float | None = None) -> tuple[City, int]:
    """Apply food once and return the change in population.

    Refresh moods after assigning new citizens. The round mood phase still
    controls whether the city enters disorder.
    """
    hydro = hydro if hydro is not None else Hydrology.from_world(game.world)
    food = city_food(game, city, hydro)
    trade = game.harbor_trade
    shipped = trade.food_delta(city.id, city.owner, game.turn) if trade is not None else 0
    city.food_stored = min(city.food_stored + food.surplus + shipped, food.food_box)
    if city.food_stored < 0:
        city.food_stored = 0
        if city.size == 0:
            return city, 0
        city.residents.pop()
        return city, -1
    if city.food_stored < food.food_box:
        return city, 0
    population = _growth_population_gain(game, city, hydro)
    if population == 0:
        return city, 0
    rules = game.scenario.rules
    default = next((index for index, citizen in enumerate(rules.citizens) if citizen.default_citizen), None)
    if default is None:
        raise ValueError('City growth needs a default citizen type')
    granary = any(rules.buildings[item.building].effects & BuildingEffect.DOUBLES_CITY_GROWTH_RATE
                  for item in effective_buildings(city, game.cities, game.players, game.world, rules))
    city.residents.extend(Resident(default, city.owner, city.id) for _ in range(population))
    city_index = next(index for index, candidate in enumerate(game.cities) if candidate.id == city.id)
    game.cities[city_index] = city
    game.cities = allocate_citizens_result(game.scenario, game.cities, game.players, game.ownership,
                                          only_city=city.id, hydro=hydro, legacy_village_yields=game.legacy_village_yields)
    city = game.cities[city_index]
    if corruption is None:
        corruption = corruption_levels(game, owner=city.owner)[city.id]
    city, _ = recalculate_moods_state(game, city, corruption, hydro=hydro)
    city.food_stored = city.food_stored // 2 if granary else 0
    return city, population
