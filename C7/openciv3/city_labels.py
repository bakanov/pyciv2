"""City label text backed by food and production calculations."""
from dataclasses import dataclass

from .cities import City
from .city_economy import city_food, city_production
from .city_growth import forecast_growth
from .city_production import queued_resource_requirements
from .corruption import corruption_levels
from .game_state import GameState
from .hydrology import Hydrology
from .rules import RuleCatalog
from .trade_network import TradeNetwork


@dataclass(frozen=True)
class CityLabel:
    name: str
    production: str
    population: str
    starving: bool
    capital: bool


def format_label(name: str, size: int, capital: bool, growth: int | None,
                 production_name: str | None, production_turns: int | None,
                 *, population_needed: int | None = None) -> CityLabel:
    growth_text = '- -' if growth is None or growth < 0 else str(growth)
    turns_text = str(production_turns) if production_turns is not None else '--'
    if population_needed is not None:
        turns_text = f'Pop. {population_needed}+'
    production = '-- : --' if production_name is None else f'{production_name} : {turns_text}'
    return CityLabel(f'{name} : {growth_text}', production, str(size),
                     growth is not None and growth < 0, capital)


def city_label(city: City, rules: RuleCatalog, growth: int | None, production_turns: int | None,
               *, population_needed: int | None = None) -> CityLabel:
    name = None if city.producing_unit is None else rules.units[city.producing_unit].name
    if city.producing_inflow is not None:
        name = city.producing_inflow.value
    if city.producing_building is not None:
        name = rules.buildings[city.producing_building].name
    settlement = f'{city.name} (Village)' if city.is_village else city.name
    return format_label(settlement, city.size, city.capital, growth, name, production_turns,
                        population_needed=population_needed)


def city_labels(game: GameState, *, disordered: frozenset[int] = frozenset(),
                city_ids: frozenset[int] | None = None) -> dict[int, CityLabel]:
    if city_ids is not None and not city_ids:
        return {}
    hydro = Hydrology.from_world(game.world)
    corruption = corruption_levels(game)
    result = {}
    network: TradeNetwork | None = None
    for city in game.cities:
        if city_ids is not None and city.id not in city_ids:
            continue
        food = city_food(game, city, hydro)
        growth = forecast_growth(game, city, food, hydro)
        production = city_production(game, city, corruption[city.id], hydro, disorder=city.disorder or city.id in disordered)
        turns = production.turns
        population_needed = production.population_needed
        if game.harbor_trade is not None and city.owner == game.human_player:
            required = queued_resource_requirements(game, city)
            if required:
                if network is None:
                    network = TradeNetwork(game, owner=city.owner)
                if not set(required).issubset(network.resources_available(city)):
                    turns = population_needed = None
        result[city.id] = city_label(city, game.scenario.rules, growth.turns, turns,
                                     population_needed=population_needed)
    return result
