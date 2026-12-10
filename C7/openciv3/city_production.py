"""City production and periodic units from constructed buildings."""
from dataclasses import dataclass

from .building_effects import effective_buildings
from .building_rules import BuildingEffect as E
from .building_rules import is_regular_harbor, is_trade_harbor
from .cities import City, CityBuilding
from .city_economy import city_production
from .game_state import GameState
from .human_production import select_human_production, uses_human_production
from .hydrology import Hydrology
from .naval_risk import movement_allowance
from .units import Unit
from .visibility import update_visibility
from .production_eligibility import can_train, can_build
from .production_cost import city_building_cost, city_unit_cost
from .trade_network import TradeNetwork
from .inflows import Inflow, WealthRule


@dataclass(frozen=True)
class WonderRaceLoss:
    owner: int
    city: str
    wonder: str
    replacement: str | None

    def message(self) -> str:
        loss = f'{self.city} lost the race to build {self.wonder}'
        if self.replacement is None:
            return f'{loss}. The city has no replacement project.'
        return f'{loss} and switched to {self.replacement}.'


def select_most_expensive(game: GameState, city: City) -> str | None:
    _, choice = select_most_expensive_state(game, city)
    return choice


def select_most_expensive_state(game: GameState, city: City) -> tuple[City, str | None]:
    """Replace a lost project while retaining its stored shields."""
    if city.is_village:
        return city.select_inflow(Inflow.WEALTH), Inflow.WEALTH.value
    if uses_human_production(game, city.owner):
        return select_human_production(game, city)
    rules = game.scenario.rules
    network = TradeNetwork(game, owner=city.owner)
    hydro = Hydrology.from_world(game.world)
    best_cost = -1
    best_unit: int | None = None
    best_building: int | None = None
    for index, unit in enumerate(rules.units):
        if can_train(game, city, index, network=network):
            cost = city_unit_cost(game, city, unit)
            if cost > best_cost:
                best_cost, best_unit = cost, index
    for index, building in enumerate(rules.buildings):
        if can_build(game, city, index, network=network, hydro=hydro):
            cost = city_building_cost(game, city, building)
            if cost > best_cost:
                best_cost, best_building = cost, index
    if best_building is not None:
        return city.select_building(best_building), rules.buildings[best_building].name
    if best_unit is not None:
        return city.select_unit(best_unit), rules.units[best_unit].name
    inflow = Inflow.WEALTH if rules.global_rules[0].wealth is not WealthRule.UNAVAILABLE else None
    return city.select_inflow(inflow), inflow.value if inflow is not None else None


def advance_building_production(game: GameState, city: City, corruption: float,
                                hydro: Hydrology | None = None, *,
                                wonder_race_losses: list[WonderRaceLoss] | None = None) -> CityBuilding | None:
    _, _, completed, losses = advance_building_production_state(game, city, corruption, hydro)
    if wonder_race_losses is not None:
        for loss in losses:
            wonder_race_losses.append(loss)
    return completed


def advance_building_production_state(
    game: GameState, city: City, corruption: float, hydro: Hydrology | None = None,
) -> tuple[GameState, City, CityBuilding | None, list[WonderRaceLoss]]:
    """Accumulate shields, construct a building, and resolve lost wonder races.

    The completed city's target is cleared for the future chooser/controller.
    """
    rules = game.scenario.rules
    city.validate_production(len(rules.units), len(rules.buildings))
    index = city.producing_building
    if index is None:
        raise ValueError('Building production requires a building target')
    building = rules.buildings[index]
    if game.harbor_trade is not None and not _has_production_resources(
            game, city, (building.required_resource1, building.required_resource2)):
        return game, city, None, []
    if building.population_cost < 0:
        raise ValueError('Building population cost cannot be negative')
    moves_capital = bool(building.effects & E.CENTER_OF_EMPIRE)
    unavailable = False
    if building.spaceship_part >= 0 or is_trade_harbor(building) or (
        is_regular_harbor(building) and any(is_trade_harbor(rules.buildings[item.building]) for item in city.buildings)
    ):
        unavailable = not can_build(game, city, index, hydro=hydro)
    else:
        unavailable = any(item.building == index for item in city.buildings) or (
            bool(building.effects & E.WONDER) and index in game.great_wonders_built) or (
            moves_capital and city.capital)
    if unavailable:
        city, _ = select_most_expensive_state(game, city)
        return game, city, None, []
    production = city_production(game, city, corruption, hydro)
    assert production.cost is not None
    stored = city.shields_stored + production.useful
    if stored < production.cost or city.size <= building.population_cost:
        city.shields_stored = min(stored, production.cost)
        return game, city, None, []
    completed = CityBuilding(index, city.owner, game.year)
    destination = -1
    if building.spaceship_part >= 0:
        destination = next((i for i, other in enumerate(game.cities) if other.owner == city.owner and other.capital), -1)
    if destination >= 0 and game.cities[destination].id != city.id:
        capital = game.cities[destination]
        capital.buildings.append(completed)
        game.cities[destination] = capital
    else:
        if is_trade_harbor(building):
            city.buildings[:] = [item for item in city.buildings if not is_regular_harbor(rules.buildings[item.building])]
        city.buildings.append(completed)
    if moves_capital:
        city.capital = True
        for city_index in range(len(game.cities)):
            other = game.cities[city_index]
            if other.owner != city.owner or other.id == city.id:
                continue
            other.capital = False
            city.buildings.extend(item for item in other.buildings if rules.buildings[item.building].spaceship_part >= 0)
            other.buildings = [item for item in other.buildings
                               if rules.buildings[item.building].spaceship_part < 0
                               and not rules.buildings[item.building].effects & E.CENTER_OF_EMPIRE]
            game.cities[city_index] = other
    if building.population_cost:
        del city.residents[-building.population_cost:]
    city.shields_stored = 0
    city.producing_building = None
    if building.effects & E.TWO_FREE_ADVANCES and building.effects & (E.WONDER | E.SMALL_WONDER):
        game.players[city.owner].free_technologies += 2
    losses: list[WonderRaceLoss] = []
    if building.effects & E.WONDER:
        game.great_wonders_built.add(index)
        scoring = game.scenario.victory_point_rules
        if scoring is not None and not game.game_over:
            game.players[city.owner].victory_points += scoring.wonder * max(0, building.cost)
        for city_index in range(len(game.cities)):
            other = game.cities[city_index]
            if other.owner != city.owner and other.producing_building == index:
                other, replacement = select_most_expensive_state(game, other)
                game.cities[city_index] = other
                losses.append(WonderRaceLoss(other.owner, other.name, building.name, replacement))
    return game, city, completed, losses


def create_city_unit(game: GameState, city: City, prototype: int) -> Unit:
    _, unit = create_city_unit_state(game, city, prototype)
    return unit


def create_city_unit_state(game: GameState, city: City, prototype: int) -> tuple[GameState, Unit]:
    rules = game.scenario.rules
    if not 0 <= prototype < len(rules.units):
        raise ValueError('Invalid unit prototype')
    experience = rules.global_rules[0].default_unit_experience
    if not 0 <= experience < len(rules.experience_levels):
        raise ValueError('Invalid default unit experience')
    kind = rules.units[prototype]
    veteran_flag = (E.VETERAN_GROUND_UNITS, E.VETERAN_SEA_UNITS, E.VETERAN_AIR_UNITS)[kind.domain]
    for item in effective_buildings(city, game.cities, game.players, game.world, rules):
        # Legacy callbacks apply each effective building, including obsolete ones.
        building = rules.buildings[item.building]
        effects = building.unit_production_effects if building.unit_production_effects is not None else building.effects
        if effects & veteran_flag:
            experience = min(experience + 1, len(rules.experience_levels) - 1)
    return create_ranked_city_unit_state(game, city, prototype, experience)


def create_ranked_city_unit_state(game: GameState, city: City, prototype: int, experience: int) -> tuple[GameState, Unit]:
    """Place a unit at the requested rank and full health."""
    rules = game.scenario.rules
    if not 0 <= prototype < len(rules.units):
        raise ValueError('Invalid unit prototype')
    if not 0 <= experience < len(rules.experience_levels):
        raise ValueError('Invalid unit experience')
    kind = rules.units[prototype]
    unit = Unit(game.allocate_unit_id(), prototype,
                city.owner, city.owner, kind.name, city.x, city.y, city.x, city.y,
                experience, rules.experience_levels[experience].base_hit_points + kind.hp_bonus, 0.0)
    unit.movement_remaining = float(movement_allowance(game, unit))
    game.units.append(unit)
    game.visibility = update_visibility(game.world, game.cities, game.units, rules, game.ownership,
                                        game.visibility, only_owner=city.owner)
    return game, unit


def turns_until_building_unit(game: GameState, city: City, item: CityBuilding) -> int | None:
    if city.is_village:
        return None
    rules = game.scenario.rules
    building = rules.buildings[item.building]
    if (building.unit_frequency <= 0 or not 0 <= building.unit_produced < len(rules.units)
            or building.rendered_obsolete_by in game.players[city.owner].known_technologies):
        return None
    return max(1, building.unit_frequency - item.unit_production_progress)


def advance_building_units(game: GameState, city: City) -> list[int]:
    _, _, created = advance_building_units_state(game, city)
    return created


def advance_building_units_state(game: GameState, city: City) -> tuple[GameState, City, list[int]]:
    """Produce scheduled units before the city processes new construction."""
    created: list[int] = []
    for index in range(len(city.buildings)):
        item = city.buildings[index]
        turns = turns_until_building_unit(game, city, item)
        if turns is None:
            continue
        if turns == 1:
            prototype = game.scenario.rules.buildings[item.building].unit_produced
            game, unit = create_city_unit_state(game, city, prototype)
            created.append(unit.id)
            item.unit_production_progress = 0
        else:
            item.unit_production_progress += 1
        city.buildings[index] = item
    return game, city, created


def advance_unit_production_state(game: GameState, city: City, corruption: float,
                                  hydro: Hydrology | None = None) -> tuple[City, Unit | None]:
    """Apply shields to a unit target and create it when population permits.

    Returns the completed unit for the future turn controller to notify the UI
    and choose the next production target. It leaves that selection unchanged.
    """
    city.validate_production(len(game.scenario.rules.units), len(game.scenario.rules.buildings))
    if city.producing_unit is None:
        raise ValueError('Unit production requires a unit target')
    prototype = game.scenario.rules.units[city.producing_unit]
    if game.harbor_trade is not None and not _has_production_resources(game, city, prototype.required_resources):
        return city, None
    if prototype.population_cost < 0:
        raise ValueError('Unit population cost cannot be negative')
    production = city_production(game, city, corruption, hydro)
    assert production.cost is not None
    stored = city.shields_stored + production.useful
    if stored < production.cost or city.size <= prototype.population_cost:
        city.shields_stored = min(stored, production.cost)
        return city, None
    # Construct before consuming population, so invalid prototype/rank data
    # cannot remove citizens without delivering a unit.
    unit = create_city_unit(game, city, city.producing_unit)
    city.shields_stored = 0
    if prototype.population_cost:
        del city.residents[-prototype.population_cost:]
    return city, unit


def advance_unit_production(game: GameState, city: City, corruption: float,
                            hydro: Hydrology | None = None) -> Unit | None:
    _, unit = advance_unit_production_state(game, city, corruption, hydro)
    return unit


def queued_resource_requirements(game: GameState, city: City) -> tuple[int, ...]:
    rules = game.scenario.rules
    if city.producing_unit is not None:
        return rules.units[city.producing_unit].required_resources
    if city.producing_building is not None:
        building = rules.buildings[city.producing_building]
        return tuple(good for good in (building.required_resource1, building.required_resource2) if good >= 0)
    return ()


def _has_production_resources(game: GameState, city: City, resources: tuple[int, ...]) -> bool:
    required = {resource for resource in resources if resource >= 0}
    if not required:
        return True
    from .trade_network import TradeNetwork
    return required.issubset(TradeNetwork(game, owner=city.owner).resources_available(city))
