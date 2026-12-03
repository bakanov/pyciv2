"""Government-specific production rushing and revalidated cost quotes."""
from dataclasses import dataclass

from .building_rules import BuildingEffect
from .cities import City
from .citizen_moods import recalculate_moods_state
from .corruption import corruption_levels
from .game_state import GameState
from .production_cost import city_building_cost, city_unit_cost


@dataclass(frozen=True)
class HurryQuote:
    city: int
    owner: int
    unit: int | None
    building: int | None
    shields: int
    gold: int
    population: int
    unhappiness: int
    population_needed: int | None = None

    def completion_warning(self) -> str:
        if self.population_needed is None:
            return ''
        return f'The project will wait until the city reaches population {self.population_needed}.'


def hurry_quote(game: GameState, city: City) -> HurryQuote:
    if not any(other.id == city.id for other in game.cities):
        raise ValueError('City no longer exists')
    rules = game.scenario.rules
    player = game.players[city.owner]
    cost = 0
    population_cost = 0
    if city.producing_unit is not None:
        unit = rules.units[city.producing_unit]
        cost = city_unit_cost(game, city, unit)
        population_cost = unit.population_cost
    elif city.producing_building is not None:
        building = rules.buildings[city.producing_building]
        if building.effects & (BuildingEffect.WONDER | BuildingEffect.SMALL_WONDER):
            raise ValueError('Wonders cannot be hurried')
        size = game.scenario.world_size
        if size is None:
            raise ValueError('Building costs require world-size rules')
        cost = city_building_cost(game, city, building)
        population_cost = building.population_cost
    else:
        raise ValueError('There is no remaining production to hurry')
    if city.shields_stored >= cost:
        raise ValueError('There is no remaining production to hurry')
    if city.disorder:
        raise ValueError('A city in disorder cannot hurry production')
    needed = cost * 2 if city.shields_stored == 0 else cost - city.shields_stored
    mode = rules.governments[player.government].hurrying
    limits = rules.global_rules[0]
    gold = 0
    population = 0
    unhappiness = 0
    if mode == 1:
        if limits.citizen_value_in_shields <= 0 or limits.turn_penalty_for_each_hurry_sacrifice <= 0:
            raise ValueError('Invalid population hurry rules')
        population = (needed + limits.citizen_value_in_shields - 1) // limits.citizen_value_in_shields
        if population * 2 > city.size:
            raise ValueError(f'Hurrying would sacrifice too many citizens ({population})')
        unhappiness = population * limits.turn_penalty_for_each_hurry_sacrifice
    elif mode == 2:
        if limits.shield_value_in_gold <= 0:
            raise ValueError('Invalid gold hurry rules')
        gold = needed * limits.shield_value_in_gold
        if gold > player.gold:
            raise ValueError(f'Hurrying requires {gold} gold')
    else:
        raise ValueError('This government cannot hurry production')
    population_needed = population_cost + 1 if city.size - population <= population_cost else None
    return HurryQuote(city.id, city.owner, city.producing_unit, city.producing_building,
                      cost, gold, population, unhappiness, population_needed)


def hurry_production_state(game: GameState, city: City, quote: HurryQuote) -> GameState:
    if hurry_quote(game, city) != quote:
        raise ValueError('Hurry cost or production changed; request a new quote')
    game.players[city.owner].gold -= quote.gold
    if quote.population:
        residents = city.residents
        del residents[-quote.population:]
        city.residents = residents
        city.pop_rush_unhappiness_turns += quote.unhappiness
        city, _ = recalculate_moods_state(game, city, corruption_levels(game)[city.id])
    city.shields_stored = quote.shields
    city_index = next(index for index, candidate in enumerate(game.cities) if candidate.id == city.id)
    game.cities[city_index] = city
    return game


def hurry_production(game: GameState, city: City, quote: HurryQuote) -> None:
    hurry_production_state(game, city, quote)
