"""Built-in building production requirements, including former Lua predicates."""
from .building_effects import (
    SPACE_RACE_VICTORY, effective_buildings, spaceship_parts_built, spaceship_requirements,
)
from .building_rules import BuildingEffect as E
from .building_rules import is_regular_harbor, is_trade_harbor
from .cities import City
from .game_state import GameState
from .world_grid import within_rank
from .hydrology import Hydrology, river_edges
from .scenario_model import REGICIDE_MODES
from .trade_network import TradeNetwork
from .unit_rules import UnitOrder, UnitAbility, UnitDomain, UnitPrototype
from .hydrology import is_water


def _available_for_production(game: GameState, owner: int, unit: UnitPrototype) -> bool:
    return (not unit.unproducible and owner in unit.available_to and unit.shield_cost > 0
            and (unit.abilities & UnitAbility.ARMY) == 0
            and ((game.scenario.options.victory_flags & REGICIDE_MODES) == 0
                 or (unit.abilities & UnitAbility.KING) == 0))


def can_train(game: GameState, city: City, index: int, *, allow_lesser_units: bool | None = None,
              network: TradeNetwork | None = None, extra_resources: frozenset[int] = frozenset()) -> bool:
    units = game.scenario.rules.units
    if not 0 <= index < len(units):
        raise ValueError('Invalid unit index')
    if city.is_village:
        return False
    unit = units[index]
    if not _available_for_production(game, city.owner, unit):
        return False
    center = game.world.tile_at(city.x, city.y)
    if center is None:
        raise ValueError('City is outside the map')
    water = any(is_water(tile) for tile in game.world.neighbors(center))
    known = game.players[city.owner].known_technologies
    network = network if network is not None else TradeNetwork(game, owner=city.owner)
    resources = network.resources_available(city).keys() | extra_resources

    def meets_requirements(target: int) -> bool:
        candidate = units[target]
        return (candidate.prerequisite < 0 or candidate.prerequisite in known) and (
            candidate.domain != UnitDomain.SEA or water) and all(resource in resources for resource in candidate.required_resources)

    if not meets_requirements(index):
        return False
    if allow_lesser_units is None:
        rules = game.scenario.rules.global_rules
        allow_lesser_units = bool(rules and rules[0].allow_lesser_unit_production)
    if allow_lesser_units:
        return True
    founds_cities = bool(unit.orders & UnitOrder.BUILD_CITY)
    return not any(_available_for_production(game, city.owner, units[target]) and meets_requirements(target)
                   and (not founds_cities or bool(units[target].orders & UnitOrder.BUILD_CITY))
                   for target in unit_upgrade_candidates(game, city.owner, index))


def unit_upgrade_candidates(game: GameState, owner: int, index: int) -> set[int]:
    units = game.scenario.rules.units
    links = game.scenario.rules.unit_upgrade_links
    chain: set[int] = set()
    current = index
    while True:
        branches = units[current].upgrade_branches
        if branches is None:
            branches = tuple(sorted(links[current], key=lambda target: units[target].name))
        targets = [target for target in branches if owner in units[target].available_to]
        if not targets:
            break
        current = targets[0]
        if current == index or current in chain:
            raise ValueError('Cyclic unit upgrade chain')
        chain.add(current)
    if not chain:
        return set()
    grandchildren = {target for direct in links[index] for target in links[direct]}
    # Find unique replacements such as the Hwach'a. Common prototypes on
    # other branches can converge much later without replacing one another.
    source = units[index]
    siblings = {target for target, upgrades in enumerate(links)
                if target != index and upgrades & grandchildren
                and units[target].unique_civilization == owner
                and units[target].domain == source.domain
                and (units[target].orders & UnitOrder.BUILD_CITY) == (source.orders & UnitOrder.BUILD_CITY)}
    return chain | siblings


def select_unit(game: GameState, city: City, index: int, *, allow_lesser_units: bool | None = None) -> None:
    if not can_train(game, city, index, allow_lesser_units=allow_lesser_units):
        raise ValueError('Unit cannot be produced in this city')
    city.select_unit(index)


def can_build(game: GameState, city: City, index: int, *, network: TradeNetwork | None = None,
              hydro: Hydrology | None = None, extra_resources: frozenset[int] = frozenset()) -> bool:
    rules = game.scenario.rules
    if not 0 <= index < len(rules.buildings):
        raise ValueError('Invalid building index')
    if city.is_village:
        return False
    building = rules.buildings[index]
    if building.is_wealth_placeholder:
        return False
    if is_trade_harbor(building) and (game.harbor_trade is None or city.owner not in game.harbor_trade.merchants):
        return False
    player = game.players[city.owner]
    known = player.known_technologies
    if building.required_advance >= 0 and building.required_advance not in known:
        return False
    if building.rendered_obsolete_by in known:
        return False
    owned_cities = [other for other in game.cities if other.owner == city.owner]
    local = effective_buildings(city, game.cities, game.players, game.world, rules)
    if building.spaceship_part < 0 and any(item.building == index for item in local):
        return False
    if is_regular_harbor(building) and any(is_trade_harbor(rules.buildings[item.building]) for item in local):
        return False
    competing = any(other.id != city.id and other.producing_building == index for other in owned_cities)
    flags = building.effects
    if flags & E.WONDER and (index in game.great_wonders_built or competing):
        return False
    if flags & E.SMALL_WONDER:
        if competing or any(item.building == index for other in owned_cities for item in other.buildings):
            return False
    part = building.spaceship_part
    if part >= 0:
        if not game.scenario.options.victory_flags & SPACE_RACE_VICTORY:
            return False
        quota = spaceship_requirements(rules).get(part, 0)
        reserved = sum(other.id != city.id and other.producing_building is not None
                       and rules.buildings[other.producing_building].spaceship_part == part
                       for other in owned_cities)
        if spaceship_parts_built(rules, owned_cities)[part] + reserved >= quota:
            return False
        if not any(rules.buildings[item.building].effects & E.BUILD_SPACESHIP_PARTS
                   and rules.buildings[item.building].rendered_obsolete_by not in known
                   for other in owned_cities for item in other.buildings):
            return False
    if flags & (E.REQUIRES_ELITE_SHIP | E.REQUIRES_VICTORIOUS_ARMY):
        return False  # These milestones are also untracked in the legacy engine.
    if flags & E.CENTER_OF_EMPIRE and city.capital:
        return False
    if building.required_building >= 0:
        prerequisites = {building.required_building}
        if is_regular_harbor(rules.buildings[building.required_building]):
            prerequisites.update(i for i, candidate in enumerate(rules.buildings) if is_trade_harbor(candidate))
        if building.number_of_required_buildings > 1:
            eligible_cities = sum(
                any(item.building in prerequisites for item in
                    effective_buildings(other, game.cities, game.players, game.world, rules))
                for other in owned_cities)
            if eligible_cities < building.number_of_required_buildings:
                return False
        elif not any(item.building in prerequisites for item in local):
            return False
    if building.required_government >= 0 and building.required_government != player.government:
        return False
    armies = sum(unit.owner == city.owner and rules.units[unit.prototype].domain == 0
                 and rules.units[unit.prototype].capacity > 0 and bool(rules.units[unit.prototype].orders & UnitOrder.UNLOAD)
                 for unit in game.units)
    if armies < building.number_of_armies_required:
        return False
    center = game.world.tile_at(city.x, city.y)
    if center is None:
        raise ValueError('City is outside the map')
    hydro = hydro if hydro is not None else Hydrology.from_world(game.world)
    centers = {(other.x, other.y) for other in game.cities}
    owners = {other.id: other.owner for other in game.cities}
    workable = [tile for tile in within_rank(game.world, center, rules.workable_rank)
                if (tile.x, tile.y) not in centers
                and owners.get(game.ownership.get((tile.x, tile.y), -1)) == city.owner]
    resources = {value for value in (building.required_resource1, building.required_resource2) if value >= 0}
    if flags & E.GOODS_MUST_BE_IN_CITY_RADIUS and not resources.issubset({tile.resource for tile in [center, *workable]}):
        return False
    network = network if network is not None else TradeNetwork(game, owner=city.owner)
    if not resources.issubset(network.resources_available(city).keys() | extra_resources):
        return False
    requirements = building.production_requirements
    if requirements is None:
        requirements = flags | (E.TOWNS_ONLY if building.towns_only else E(0))
    if requirements & E.COASTAL_INSTALLATION and not hydro.coastal(game.world, center):
        return False
    if requirements & E.MUST_BE_NEAR_RIVER and not river_edges(game.world, center):
        return False
    if requirements & E.MUST_BE_NEAR_WATER and not (river_edges(game.world, center) or any(
            river_edges(game.world, tile) or (tile.x, tile.y) in hydro.freshwater for tile in workable)):
        return False
    limits = rules.global_rules[0]
    if requirements & E.TOWNS_ONLY and city.size > limits.maximum_level1_city_size:
        return False
    if requirements & E.ALLOWS_CITY_SIZE2 and (city.size > limits.maximum_level1_city_size or hydro.fresh_access(game.world, center)):
        return False
    if requirements & E.ALLOWS_CITY_SIZE3 and city.size > limits.maximum_level2_city_size:
        return False
    if requirements & E.FORBIDDEN_PALACE:
        size = game.scenario.world_size
        if size is None:
            raise ValueError('Forbidden palace requires world-size rules')
        if len(owned_cities) < size.optimal_cities // 2 or any(rules.buildings[item.building].effects & E.CENTER_OF_EMPIRE for item in local):
            return False
    return True


def select_building(game: GameState, city: City, index: int) -> None:
    if not can_build(game, city, index):
        raise ValueError('Building cannot be produced in this city')
    city.select_building(index)
