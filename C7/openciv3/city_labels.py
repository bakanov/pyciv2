"""City label text backed by food and production calculations."""
from dataclasses import dataclass

from .city_economy import city_food, city_production
from .corruption import corruption_levels
from .game_state import GameState
from .hydrology import Hydrology


@dataclass(frozen=True)
class CityLabel:
    name: str
    production: str
    population: str
    starving: bool
    capital: bool


def format_label(name: str, size: int, capital: bool, growth: int | None,
                 production_name: str | None, production_turns: int | None) -> CityLabel:
    growth_text = '- -' if growth is None or growth < 0 else str(growth)
    turns_text = str(production_turns) if production_turns is not None else '--'
    production = '-- : --' if production_name is None else f'{production_name} : {turns_text}'
    return CityLabel(f'{name} : {growth_text}', production, str(size),
                     growth is not None and growth < 0, capital)


def city_labels(game: GameState, *, disordered: frozenset[int] = frozenset()) -> dict[int, CityLabel]:
    hydro = Hydrology.from_world(game.world)
    corruption = corruption_levels(game)
    result = {}
    for city in game.cities:
        food = city_food(game, city, hydro)
        production = city_production(game, city, corruption[city.id], hydro, disorder=city.disorder or city.id in disordered)
        name = None if city.producing_unit is None else game.scenario.rules.units[city.producing_unit].name
        if city.producing_inflow is not None:
            name = city.producing_inflow.value
        if city.producing_building is not None:
            name = game.scenario.rules.buildings[city.producing_building].name
        result[city.id] = format_label(city.name, city.size, city.capital, food.turns, name, production.turns)
    return result
