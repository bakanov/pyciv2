"""City tile yields and timing calculations used by the UI and turn engine."""
from dataclasses import dataclass
from math import floor

from .binary import single_precision
from .building_effects import effective_buildings
from .building_rules import BuildingEffect
from .cities import City
from .game_state import GameState
from .hydrology import Hydrology, river_edges
from .rules import Yield
from .rules import TechnologyEffect
from .inflows import Inflow, WealthRule, wealth_commerce
from .yields import tile_yield
from .world import Tile


_TRADE_IMPROVEMENTS = frozenset(('airport', 'bank', 'commercial dock', 'harbor', 'trade harbor', 'marketplace', 'stock exchange'))
_TOURISM_AGES = (1000, 1501, 1751, 1876, 2001, 2251, 2501)


@dataclass(frozen=True)
class CorruptibleYield:
    useful: int
    lost: int


def after_corruption(value: int, corruption: float, *, disabled: bool = False) -> CorruptibleYield:
    if value < 0 or not 0 <= corruption <= 1:
        raise ValueError('Invalid yield or corruption fraction')
    if disabled:
        return CorruptibleYield(0, value)
    retained_fraction = single_precision(1 - single_precision(corruption))
    useful = max(int(value > 0), round(single_precision(single_precision(value) * retained_fraction)))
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


def production_forecast(city: City, shield_cost: int, population_cost: int,
                        useful_shields: int) -> tuple[int | None, int | None]:
    """Return turns to completion or the minimum population the city still needs."""
    if city.size <= population_cost:
        return None, population_cost + 1
    if city.shields_stored >= shield_cost:
        return 1, None
    return production_turns(shield_cost, city.shields_stored, useful_shields), None


def food_box(size: int, town_limit: int, city_limit: int,
             capacities: tuple[int, int, int] = (20, 40, 60)) -> int:
    return capacities[0] if size <= town_limit else capacities[1] if size <= city_limit else capacities[2]


def worked_tile_yields(game: GameState, city: City, hydro: Hydrology | None = None,
                       *, apply_tile_penalty: bool = True) -> list[tuple[Tile, Yield]]:
    """The free center and the worked tiles, in resident order."""
    world, rules = game.world, game.scenario.rules
    hydro = hydro if hydro is not None else Hydrology.from_world(world)
    player = game.players[city.owner]
    civilization = game.scenario.civilizations[city.owner]
    buildings = [rules.buildings[item.building]
                 for item in effective_buildings(city, game.cities, game.players, world, rules)]
    center = world.tile_at(city.x, city.y)
    if center is None:
        raise ValueError('City is outside the map')
    village = game.uses_village_economy(city)
    center_yield = tile_yield(center, player, civilization, rules, center=city,
        freshwater=hydro.fresh_access(world, center), coastal=hydro.coastal(world, center),
        city_buildings=buildings, river=bool(river_edges(world, center)),
        apply_tile_penalty=apply_tile_penalty, for_village=village)
    values = [(center, center_yield)]
    for resident in city.residents:
        if resident.tile_worked is None:
            continue
        tile = world.tile_at(*resident.tile_worked)
        if tile is None:
            raise ValueError('Citizen works an invalid tile')
        value = tile_yield(tile, player, civilization, rules, city_buildings=buildings,
                           river=bool(river_edges(world, tile)), apply_tile_penalty=apply_tile_penalty, for_village=village)
        values.append((tile, value))
    return values


def city_tile_yields(game: GameState, city: City, hydro: Hydrology | None = None) -> Yield:
    total = Yield(0, 0, 0)
    for _, value in worked_tile_yields(game, city, hydro):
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
    population_needed: int | None = None


def city_production(game: GameState, city: City, corruption: float,
                    hydro: Hydrology | None = None, *, disorder: bool | None = None) -> CityProduction:
    from .production_cost import city_building_cost, city_unit_cost
    rules = game.scenario.rules
    city.validate_production(len(rules.units), len(rules.buildings))
    if game.uses_village_economy(city):
        return CityProduction(0, 0, 0, None, None)
    player = game.players[city.owner]
    total = city_tile_yields(game, city, hydro)
    yield_ = after_corruption(total.shields, corruption,
        disabled=(city.disorder if disorder is None else disorder) or game.scenario.rules.governments[player.government].transition_type)
    cost = 0
    population_cost = 0
    if city.producing_unit is not None:
        unit = rules.units[city.producing_unit]
        cost = city_unit_cost(game, city, unit)
        population_cost = unit.population_cost
    elif city.producing_building is not None:
        building = rules.buildings[city.producing_building]
        cost = city_building_cost(game, city, building)
        population_cost = building.population_cost
    else:
        return CityProduction(total.shields, yield_.useful, yield_.lost, None, None)
    turns, population_needed = production_forecast(city, cost, population_cost, yield_.useful)
    return CityProduction(total.shields, yield_.useful, yield_.lost, cost, turns, population_needed)


@dataclass(frozen=True)
class Commerce:
    corrupted: int
    taxes: int
    beakers: int
    happiness: int
    wealth: int = 0
    tourism: int = 0
    taxable_commerce: int = 0


def split_commerce(useful: int, science_rate: int, luxury_rate: int) -> tuple[int, int, int]:
    """Round science and luxury down separately and send the remainder to taxes."""
    if useful < 0 or min(science_rate, luxury_rate) < 0 or science_rate + luxury_rate > 10:
        raise ValueError('Invalid commerce or slider allocation')
    science = useful * science_rate // 10
    luxury = useful * luxury_rate // 10
    return useful - science - luxury, science, luxury


def _tourism_bonus(age: int) -> int:
    bonus = 0
    for threshold in _TOURISM_AGES:
        if age < threshold:
            break
        bonus += 2
    return bonus


def city_commerce(game: GameState, city: City, corruption: float,
                  hydro: Hydrology | None = None, *, disorder: bool | None = None,
                  respect_disorder: bool = True, science_rate: int | None = None) -> Commerce:
    player = game.players[city.owner]
    rules = game.scenario.rules
    tourism = sum(_tourism_bonus(game.year - item.year) for item in city.buildings
                  if rules.buildings[item.building].effects & BuildingEffect.TOURIST_ATTRACTION)
    gross = city_tile_yields(game, city, hydro).commerce + tourism
    adjusted = after_corruption(gross, corruption, disabled=rules.governments[player.government].transition_type
                                or ((city.disorder if disorder is None else disorder) and respect_disorder))
    village = game.uses_village_economy(city)
    rate = player.science_rate if science_rate is None else science_rate
    taxes, science, luxury = (adjusted.useful, 0, 0) if village else split_commerce(adjusted.useful, rate, player.luxury_rate)
    # Only locally constructed, nonobsolete buildings supply these bonuses.
    tax_bonus = 0.0
    science_bonus = 0.0
    happiness_bonus = 0.0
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
        if not village:
            science += specialist.research
        luxury += specialist.luxuries
    wealth = 0
    if city.producing_inflow == Inflow.WEALTH and rules.global_rules[0].wealth is WealthRule.COMMERCE:
        if village:
            wealth = 1  # Retain the minimum Wealth income without consuming shields.
        else:
            shields = city_production(game, city, corruption, hydro, disorder=disorder).useful
            doubled = any(technology.effects & TechnologyEffect.DOUBLE_WEALTH
                          for index, technology in enumerate(rules.technologies) if index in player.known_technologies)
            ratio = rules.global_rules[0].shields_cost_per_gold
            if city.is_village and ratio <= 0:
                ratio = 4  # Replaying a village in an older native checkpoint.
            wealth = wealth_commerce(shields, ratio, doubled)
    taxable = adjusted.useful if game.diplomacy.experimental else 0
    return Commerce(adjusted.lost, taxes, science, luxury, wealth, tourism, taxable)


def pays_trade_maintenance(game: GameState, owner: int) -> bool:
    buildings = game.scenario.rules.buildings
    known = game.players[owner].known_technologies
    wonders = {index for index in game.great_wonders_built
               if buildings[index].effects & BuildingEffect.PAYS_TRADE_MAINTENANCE
               and buildings[index].rendered_obsolete_by not in known}
    return bool(wonders) and any(item.building in wonders
                                 for city in game.cities if city.owner == owner for item in city.buildings)


def city_maintenance(game: GameState, city: City, *, trade_maintenance_paid: bool | None = None) -> int:
    """Charge upkeep for constructed buildings after applying the trade exemption."""
    if trade_maintenance_paid is None:
        trade_maintenance_paid = pays_trade_maintenance(game, city.owner)
    total = 0
    for item in city.buildings:
        building = game.scenario.rules.buildings[item.building]
        if trade_maintenance_paid:
            identifier = building.civilopedia_entry or building.name
            improvement = identifier.casefold().removeprefix('bldg_').replace('_', ' ')
            if improvement in _TRADE_IMPROVEMENTS:
                continue
        total += building.maintenance_cost
    return total
