"""City tile yields and timing calculations used by the UI and turn engine."""
from dataclasses import dataclass
from math import floor

from .building_effects import effective_buildings
from .cities import City
from .game_state import GameState
from .hydrology import Hydrology, river_edges
from .rules import Yield
from .rules import TechnologyEffect
from .inflows import Inflow, WealthRule, wealth_commerce
from .yields import tile_yield


@dataclass(frozen=True)
class CorruptibleYield:
    useful: int
    lost: int


def after_corruption(value: int, corruption: float, *, disabled: bool = False) -> CorruptibleYield:
    if value < 0 or not 0 <= corruption <= 1:
        raise ValueError('Invalid yield or corruption fraction')
    useful = 0 if disabled else max(int(value > 0), round(value * (1 - corruption)))
    return CorruptibleYield(useful, value - useful)


def growth_turns(food_stored: int, food_needed: int, surplus: int) -> int | None:
    """None means stalled, -1 means starvation; nonnegative values are turns."""
    if surplus == 0 or food_stored > food_needed:
        return None
    if surplus < 0:
        return -1
    return (food_needed - food_stored + surplus - 1) // surplus


def production_turns(shield_cost: int, shields_stored: int, useful_shields: int) -> int | None:
    if useful_shields < 0:
        raise ValueError('Useful shields must not be negative')
    if useful_shields == 0:
        return None
    return max(1, (shield_cost - shields_stored + useful_shields - 1) // useful_shields)


def food_box(size: int, town_limit: int, city_limit: int,
             capacities: tuple[int, int, int] = (20, 40, 60)) -> int:
    return capacities[0] if size <= town_limit else capacities[1] if size <= city_limit else capacities[2]


def city_tile_yields(game: GameState, city: City, hydro: Hydrology | None = None) -> Yield:
    """Sum the free center and worked tiles; specialists have no worked tile."""
    world, rules = game.world, game.scenario.rules
    hydro = hydro if hydro is not None else Hydrology.from_world(world)
    player = game.players[city.owner]
    civilization = game.scenario.civilizations[city.owner]
    buildings = [rules.buildings[item.building]
                 for item in effective_buildings(city, game.cities, game.players, world, rules)]
    center = world.tile_at(city.x, city.y)
    if center is None:
        raise ValueError('City is outside the map')
    total = tile_yield(center, player, civilization, rules, center=city,
        freshwater=hydro.fresh_access(world, center), coastal=hydro.coastal(world, center),
        city_buildings=buildings, river=bool(river_edges(world, center)))
    for resident in city.residents:
        if resident.tile_worked is None:
            continue
        tile = world.tile_at(*resident.tile_worked)
        if tile is None:
            raise ValueError('Citizen works an invalid tile')
        value = tile_yield(tile, player, civilization, rules, city_buildings=buildings,
                           river=bool(river_edges(world, tile)))
        total = Yield(total.food + value.food, total.shields + value.shields, total.commerce + value.commerce)
    return total


@dataclass(frozen=True)
class CityFood:
    produced: int
    consumed: int
    surplus: int
    food_box: int
    turns: int | None


def city_food(game: GameState, city: City, hydro: Hydrology | None = None) -> CityFood:
    total = city_tile_yields(game, city, hydro)
    limits = game.scenario.rules.global_rules[0]
    required_food = food_box(city.size, limits.maximum_level1_city_size, limits.maximum_level2_city_size, limits.food_boxes)
    consumed = city.size * limits.food_consumption_per_citizen
    surplus = total.food - consumed
    return CityFood(total.food, consumed, surplus, required_food, growth_turns(city.food_stored, required_food, surplus))


@dataclass(frozen=True)
class CityProduction:
    gross: int
    useful: int
    lost: int
    cost: int | None
    turns: int | None


def city_production(game: GameState, city: City, corruption: float,
                    hydro: Hydrology | None = None, *, disorder: bool | None = None) -> CityProduction:
    from .production_cost import unit_cost, city_building_cost
    rules = game.scenario.rules
    city.validate_production(len(rules.units), len(rules.buildings))
    player = game.players[city.owner]
    total = city_tile_yields(game, city, hydro)
    yield_ = after_corruption(total.shields, corruption,
        disabled=(city.disorder if disorder is None else disorder) or game.scenario.rules.governments[player.government].transition_type)
    cost = None if city.producing_unit is None else unit_cost(game.scenario.rules.units[city.producing_unit],
                    player.human, game.scenario.difficulties[game.difficulty])
    if city.producing_building is not None:
        cost = city_building_cost(game, city, rules.buildings[city.producing_building])
    return CityProduction(total.shields, yield_.useful, yield_.lost, cost,
                          None if cost is None else production_turns(cost, city.shields_stored, yield_.useful))


@dataclass(frozen=True)
class Commerce:
    corrupted: int
    taxes: int
    beakers: int
    happiness: int
    wealth: int = 0


def split_commerce(useful: int, science_rate: int, luxury_rate: int) -> tuple[int, int, int]:
    """Return taxes/science/luxury, giving science priority on rounding ties."""
    if useful < 0 or min(science_rate, luxury_rate) < 0 or science_rate + luxury_rate > 10:
        raise ValueError('Invalid commerce or slider allocation')
    science = (useful * science_rate + 5) // 10
    luxury = min((useful * luxury_rate + 5) // 10, useful - science)
    return useful - science - luxury, science, luxury


def city_commerce(game: GameState, city: City, corruption: float,
                  hydro: Hydrology | None = None, *, disorder: bool | None = None,
                  respect_disorder: bool = True) -> Commerce:
    from .building_rules import BuildingEffect
    player = game.players[city.owner]
    rules = game.scenario.rules
    gross = city_tile_yields(game, city, hydro).commerce
    adjusted = after_corruption(gross, corruption, disabled=rules.governments[player.government].transition_type
                                or ((city.disorder if disorder is None else disorder) and respect_disorder))
    taxes, science, luxury = split_commerce(adjusted.useful, player.science_rate, player.luxury_rate)
    # Only locally constructed, nonobsolete buildings supply these bonuses.
    tax_bonus = science_bonus = happiness_bonus = 0.0
    for item in city.buildings:
        building = rules.buildings[item.building]
        if building.rendered_obsolete_by in player.known_technologies:
            continue
        effects = building.effects
        tax_bonus += (0.5 * bool(effects & BuildingEffect.PLUS50_PERCENT_COMMERCE)
                      if building.commerce_bonus is None else building.commerce_bonus)
        happiness_bonus += (0.5 * bool(effects & BuildingEffect.PLUS50_PERCENT_LUXURY)
                            if building.luxury_bonus is None else building.luxury_bonus)
        science_bonus += ((0.5 * bool(effects & BuildingEffect.PLUS50_PERCENT_RESEARCH)
                           + bool(effects & BuildingEffect.DOUBLES_RESEARCH_OUTPUT))
                          if building.research_bonus is None else building.research_bonus)
    taxes = floor(taxes * (1 + tax_bonus))
    science = floor(science * (1 + science_bonus))
    luxury = floor(luxury * (1 + happiness_bonus))
    for resident in city.residents:
        specialist = rules.citizens[resident.citizen_type]
        taxes += specialist.taxes
        science += specialist.research
        luxury += specialist.luxuries
    wealth = 0
    if city.producing_inflow == Inflow.WEALTH and rules.global_rules[0].wealth is WealthRule.COMMERCE:
        shields = city_production(game, city, corruption, hydro, disorder=disorder).useful
        doubled = any(technology.effects & TechnologyEffect.DOUBLE_WEALTH
                      for index, technology in enumerate(rules.technologies) if index in player.known_technologies)
        wealth = wealth_commerce(shields, rules.global_rules[0].shields_cost_per_gold, doubled)
    return Commerce(adjusted.lost, taxes, science, luxury, wealth)


def city_maintenance(game: GameState, city: City) -> int:
    """Match the existing raw maintenance sum, including obsolete buildings."""
    return sum(game.scenario.rules.buildings[item.building].maintenance_cost for item in city.buildings)
