"""Default production when a city controlled by the player needs a project."""

from civ3_ai.war_strategy import military_prototype

from .building_rules import Building, BuildingEffect as E
from .cities import City, starting_city_unit
from .game_state import GameState
from .hydrology import Hydrology
from .inflows import Inflow, WealthRule
from .production_cost import city_building_cost, city_unit_cost
from .production_eligibility import can_build, can_train
from .trade_network import TradeNetwork
from .unit_rules import UnitOrder, UnitPrototype, UnitStrategy
from .worker_rules import is_worker_prototype


def uses_human_production(game: GameState, owner: int) -> bool:
    return (owner == game.human_player and game.is_human_controlled(game.players[owner])
            and not game.legacy_human_production)


def _building_priority(building: Building) -> int:
    effects = building.effects
    water = effects if building.water_yield_effects is None else building.water_yield_effects
    if ((building.research_bonus is not None and building.research_bonus > 0.0) or effects & (
            E.PLUS50_PERCENT_RESEARCH | E.DOUBLES_RESEARCH_OUTPUT | E.GAIN_ANY_TECH_KNOWN_BY_TWO_CIVS
            | E.TWO_FREE_ADVANCES)):
        return 0
    if building.culture > 0:
        return 1
    if (water & E.INCREASES_FOOD_IN_WATER or effects & (
            E.DOUBLES_CITY_GROWTH_RATE | E.DOUBLE_CITY_GROWTH | E.ALLOWS_CITY_SIZE2 | E.ALLOWS_CITY_SIZE3)):
        return 2
    if ((building.commerce_bonus is not None and building.commerce_bonus > 0.0)
            or water & E.INCREASES_TRADE_IN_WATER or effects & (
            E.PLUS50_PERCENT_COMMERCE | E.INCREASED_TRADE | E.INCREASES_LUXURY_TRADE | E.ALLOWS_WATER_TRADE
            | E.ALLOWS_AIR_TRADE | E.REDUCES_CORRUPTION | E.TREASURY_EARNS_INTEREST | E.PAYS_TRADE_MAINTENANCE
            | E.TOURIST_ATTRACTION)):
        return 3
    if (building.content_faces > 0 or building.content_faces_all_cities > 0 or building.doubles_happiness >= 0
            or (building.luxury_bonus is not None and building.luxury_bonus > 0.0) or effects & (
                E.PLUS50_PERCENT_LUXURY | E.REDUCES_WAR_WEARINESS | E.REDUCED_WAR_WEARINESS)):
        return 4
    return 5


def _settlement_unit(unit: UnitPrototype) -> bool:
    return bool(unit.orders & UnitOrder.BUILD_CITY or unit.strategies & UnitStrategy.SETTLE)


def _workers_needed(game: GameState, city: City, worker_types: frozenset[int]) -> bool:
    employed = 0
    for unit in game.units:
        if unit.owner == city.owner and unit.hit_points > 0 and unit.prototype in worker_types:
            if unit.worker_job is None:
                return False
            employed += 1
    settlements = [other for other in game.cities if other.owner == city.owner and other.size > 0]
    queued = sum(other.id != city.id and other.producing_unit is not None and other.producing_unit in worker_types
                 for other in settlements)
    return 2 * (employed + queued) < 3 * len(settlements)


def select_human_production(game: GameState, city: City, hydro: Hydrology | None = None) -> tuple[City, str | None]:
    """Choose one legal project without changing the player's existing shields."""
    if city.is_village:
        return city.select_inflow(Inflow.WEALTH), Inflow.WEALTH.value
    rules = game.scenario.rules
    network = TradeNetwork(game, owner=city.owner)
    hydro = Hydrology.from_world(game.world) if hydro is None else hydro
    has_capital = any(other.owner == city.owner and other.capital for other in game.cities)
    best_building: int | None = None
    best_priority = (6, 0)
    for index, building in enumerate(rules.buildings):
        # A Palace moves the existing capital. That order is a player decision.
        if has_capital and building.effects & E.CENTER_OF_EMPIRE:
            continue
        if can_build(game, city, index, network=network, hydro=hydro):
            priority = (_building_priority(building), city_building_cost(game, city, building))
            if priority < best_priority:
                best_building, best_priority = index, priority
    if best_building is not None:
        return city.select_building(best_building), rules.buildings[best_building].name

    workers = frozenset(index for index, unit in enumerate(rules.units)
                        if not _settlement_unit(unit)
                        and (is_worker_prototype(unit) or unit.name.strip().casefold() == 'общинник'))
    if workers and _workers_needed(game, city, workers):
        worker = min((index for index in range(len(rules.units)) if index in workers
                      and can_train(game, city, index, network=network)),
                     key=lambda index: (city_unit_cost(game, city, rules.units[index]), index), default=None)
        if worker is not None:
            return city.select_unit(worker), rules.units[worker].name

    military = max((index for index, unit in enumerate(rules.units)
                    if index not in workers and not _settlement_unit(unit) and military_prototype(unit)
                    and can_train(game, city, index, network=network)),
                   key=lambda index: city_unit_cost(game, city, rules.units[index]), default=None)
    if military is not None:
        return city.select_unit(military), rules.units[military].name
    settings = rules.global_rules[0]
    if settings.wealth is WealthRule.NO_YIELD or (
            settings.wealth is WealthRule.COMMERCE and settings.shields_cost_per_gold > 0):
        return city.select_inflow(Inflow.WEALTH), Inflow.WEALTH.value
    return city.select_inflow(None), None


def select_starting_human_production(game: GameState, owner: int) -> GameState:
    """Replace the BIQ importer's starter queues in a new campaign."""
    if not game.world.cities:
        return game
    authored = {(city.x, city.y) for city in game.world.cities}
    rules = game.scenario.rules
    starting_unit = starting_city_unit(rules)
    if starting_unit >= len(rules.units):
        return game
    unit = starting_unit if starting_unit >= 0 else None
    pending = [index for index, city in enumerate(game.cities) if city.owner == owner and city.size > 0
               and not city.is_village and city.shields_stored == 0 and (city.x, city.y) in authored
               and city.producing_unit == unit and city.producing_building is None and city.producing_inflow is None]
    for index in pending:
        game.cities[index] = game.cities[index].select_inflow(None)
    for index in pending:
        game.cities[index] = select_human_production(game, game.cities[index])[0]
    return game
