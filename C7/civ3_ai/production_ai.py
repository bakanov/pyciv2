"""Production policy evaluated from legal city options and current priorities.

Eligibility is always decided by production rules. This module ranks the
resulting units, buildings, and recurring outputs using worker needs, expansion
pressure, defenses, and current effects. Expansion status comes from settler
planning rather than assumptions; the returned choice is applied by city rules.
"""
from openciv3.building_effects import culture_rates
from openciv3.building_rules import BuildingEffect as E
from openciv3.cities import City, CitizenMood
from openciv3.city_economy import city_food, city_production, production_turns
from .explorer_ai import plan_exploration
from openciv3.game_state import GameState
from strategy.grid import within_rank
from openciv3.hydrology import Hydrology
from openciv3.players import Player
from openciv3.production_cost import city_building_cost
from openciv3.trade_network import TradeNetwork
from openciv3.production_cost import unit_cost
from openciv3.player_economy import unit_support
from openciv3.unit_entry import can_defend_on_land
from openciv3.unit_rules import UnitOrder, UnitDomain
from openciv3.units import Unit
from openciv3.world import Overlay
from dataclasses import dataclass
from random import Random
from typing import Literal
from openciv3.production_eligibility import can_train, can_build
from .settler_locations import settlement_scores, count_open_sites
from openciv3.inflows import Inflow, WealthRule
from openciv3.unit_missions import reserved_settlements as mission_reservations
from openciv3.worker_rules import is_worker_prototype


UNAVAILABLE_SCORE: float = -1e300


@dataclass(frozen=True)
class ProductionChoice:
    kind: Literal['unit', 'building', 'wealth', 'idle']
    index: int | None
    score: float

    def apply(self, city: City) -> City:
        if self.kind == 'wealth':
            city = city.select_inflow(Inflow.WEALTH)
        elif self.kind == 'idle':
            city = city.select_inflow(None)
        elif self.index is None:
            raise ValueError('Unit/building choice requires an index')
        elif self.kind == 'unit':
            city = city.select_unit(self.index)
        else:
            city = city.select_building(self.index)
        return city


def choose_production(game: GameState, city: City, corruption: float, *, rng: Random,
                      worker_types: frozenset[int],
                      reserved_settlements: frozenset[tuple[int, int]] | None = None,
                      unescorted_settler: bool = False) -> ProductionChoice:
    """Rank legal targets with legacy 90–109% random score variation.

    The caller supplies this player's actual mission state and persistent RNG.
    Selection is read-only; apply the returned choice after the caller commits.
    """
    rules = game.scenario.rules
    player = game.players[city.owner]
    if reserved_settlements is None:
        reserved_settlements = mission_reservations(game, city.owner)
    if not unescorted_settler:
        unescorted_settler = any(unit.owner == city.owner and (unit.x, unit.y) == (city.x, city.y)
            and unit.settler_mission is not None and unit.settler_mission.escort is None for unit in game.units)
    unescorted = True if unescorted_settler else False
    network = TradeNetwork(game, owner=city.owner)
    hydro = Hydrology.from_world(game.world)
    units = [index for index in range(len(rules.units)) if can_train(game, city, index, network=network)]
    buildings = [index for index in range(len(rules.buildings)) if can_build(game, city, index, network=network, hydro=hydro)]
    sites = settlement_scores(game, player, (city.x, city.y), reserved=reserved_settlements)
    open_sites = count_open_sites(game, sites)
    cities = sum(other.owner == city.owner for other in game.cities)
    expanding = cities < 5 or open_sites > cities * 2
    best_attack = max((rules.units[index].attack for index in units), default=0)
    best_defense = max((rules.units[index].defense for index in units), default=0)
    choices: list[ProductionChoice] = []
    for index in units:
        score = score_unit(game, city, index, corruption, best_attack=best_attack, best_defense=best_defense,
            open_city_spots=open_sites, expanding=expanding, unescorted_settler=unescorted,
            worker_types=worker_types, network=network, hydro=hydro)
        choices.append(ProductionChoice('unit', index, score * rng.randrange(90, 110) / 100))
    for index in buildings:
        score = score_building(game, city, index, corruption, expanding=expanding, network=network, hydro=hydro)
        choices.append(ProductionChoice('building', index, score * rng.randrange(90, 110) / 100))
    wealth_rule = rules.global_rules[0].wealth
    if wealth_rule is not WealthRule.UNAVAILABLE:
        wealth = 100 - player.gold if wealth_rule is WealthRule.COMMERCE and weak_economy(player) else -1000
        choices.append(ProductionChoice('wealth', None, wealth * rng.randrange(90, 110) / 100))
    return max(choices, key=lambda choice: choice.score, default=ProductionChoice('idle', None, 0))


def score_unit(game: GameState, city: City, index: int, corruption: float, *,
               best_attack: int, best_defense: int, open_city_spots: int,
               expanding: bool, unescorted_settler: bool,
               worker_types: frozenset[int], network: TradeNetwork | None = None,
               hydro: Hydrology | None = None) -> float:
    """Score a legal unit against the city and the player’s active missions."""
    rules = game.scenario.rules
    unit = rules.units[index]
    player = game.players[city.owner]
    own_cities = [other for other in game.cities if other.owner == city.owner]
    at_war = any(other.included and not other.barbarian and not other.defeated
                 and game.diplomacy.at_war(city.owner, other.civilization) for other in game.players)
    guarded = any(other.owner == city.owner and (other.x, other.y) == (city.x, city.y)
                  and can_defend_on_land(game, other) for other in game.units)
    if (not guarded or unescorted_settler) and unit.defense == 0:
        return UNAVAILABLE_SCORE
    hydro = hydro if hydro is not None else Hydrology.from_world(game.world)
    center = game.world.tile_at(city.x, city.y)
    if center is None:
        raise ValueError('City is outside the map')
    if unit.domain == UnitDomain.SEA:
        if at_war or not hydro.coastal(game.world, center):
            return UNAVAILABLE_SCORE
        targets = game.visibility[city.owner].exploration_targets
        explorers = sum(other.owner == city.owner and other.id in targets
                        and rules.units[other.prototype].domain == UnitDomain.SEA for other in game.units)
        if explorers >= 4:
            return UNAVAILABLE_SCORE
        candidate = Unit(-1, index, city.owner, city.owner, unit.name, city.x, city.y,
                         city.x, city.y, rules.global_rules[0].default_unit_experience, 1, float(unit.movement))
        if plan_exploration(game, candidate, reserve=False) is None:
            return UNAVAILABLE_SCORE
    production = city_production(game, city, corruption, hydro)
    cost = unit_cost(unit, player.human, game.scenario.difficulties[game.difficulty])
    turns = production_turns(cost, city.shields_stored, production.useful)
    turn_penalty = 2147483647 if turns is None else turns
    food = city_food(game, city, hydro)
    # Legacy timing uses -1 for starvation and MaxValue for stalled growth.
    growth = 2147483647 if food.turns is None else food.turns
    if unit.population_cost >= city.size and not (unit.population_cost == city.size and turn_penalty >= growth):
        return UNAVAILABLE_SCORE
    weight = 15 if at_war else 10
    population_penalty = 10 * unit.population_cost
    # Zero maxima contribute zero instead of the legacy 0/0 NaN.
    score: float = (unit.attack / best_attack if best_attack else 0.0) * weight
    score += (unit.defense / best_defense if best_defense else 0.0) * weight
    score -= turn_penalty + population_penalty
    support = unit_support(game, player).cost
    if support > 0 and not at_war and not expanding:
        score -= support // 2
        if weak_economy(player):
            score -= support * 2
    if unit.orders & UnitOrder.BUILD_CITY:
        settlers_building = sum(other.producing_unit is not None and bool(rules.units[other.producing_unit].orders & UnitOrder.BUILD_CITY)
                                for other in own_cities)
        if open_city_spots <= settlers_building:
            return UNAVAILABLE_SCORE
        if open_city_spots > len(own_cities):
            score += population_penalty * min(3, open_city_spots // len(own_cities))
        if game.scenario.world_size is not None and len(own_cities) > game.scenario.world_size.optimal_cities:
            score *= 2 / 3
    if index in worker_types:
        ignored = Overlay.POLLUTION | Overlay.CRATERS | Overlay.BARBARIAN_CAMP
        unimproved = sum(not bool(tile.overlays & ~ignored) for resident in city.residents
            if resident.tile_worked is not None and (tile := game.world.tile_at(*resident.tile_worked)) is not None)
        workers = sum(other.owner == city.owner and other.prototype in worker_types for other in game.units)
        if unimproved > 0 and workers < len(own_cities) * 1.5:
            score += population_penalty * min(3, 1 + unimproved)
        network = network if network is not None else TradeNetwork(game, owner=city.owner)
        if len(own_cities) > 4 and not network.connected_to_capital(city):
            score += 10
    return score


def weak_economy(player: Player) -> bool:
    return player.luxury_rate == 0 and player.science_rate == 0 and player.gold < 100


def score_building(game: GameState, city: City, index: int, corruption: float, *,
                   expanding: bool, network: TradeNetwork | None = None,
                   hydro: Hydrology | None = None) -> float:
    rules = game.scenario.rules
    building = rules.buildings[index]
    player = game.players[city.owner]
    at_war = any(other.included and not other.barbarian and not other.defeated
                 and game.diplomacy.at_war(city.owner, other.civilization) for other in game.players)
    network = network if network is not None else TradeNetwork(game, owner=city.owner)
    hydro = hydro if hydro is not None else Hydrology.from_world(game.world)
    score = 0.0
    flags = building.effects
    if flags & E.INCREASES_LUXURY_TRADE:
        luxuries = network.luxury_count(city)
        score += max(city.size - luxuries, 0) * (luxuries // 2)
    limits = rules.global_rules[0]
    food = city_food(game, city, hydro)
    if flags & E.ALLOWS_CITY_SIZE2 and city.size == limits.maximum_level1_city_size and food.surplus > 0:
        score += 50
    if flags & E.ALLOWS_CITY_SIZE3 and city.size == limits.maximum_level2_city_size and food.surplus > 0:
        score += 70
    if building.is_wall:
        score += 20 if at_war else 8
    production = city_production(game, city, corruption, hydro)
    if flags & E.REDUCES_CORRUPTION:
        if city.capital:
            return UNAVAILABLE_SCORE
        if production.useful > 0 and production.lost / production.useful > 0.15:
            score += production.lost * 8
    if building.content_faces > 0:
        unhappy = sum(resident.mood == CitizenMood.UNHAPPY for resident in city.residents)
        entertainers = sum(rules.citizens[resident.citizen_type].luxuries > 0 for resident in city.residents)
        if unhappy > 0 or (player.luxury_rate > 3 and city.size > 4):
            score += (min(unhappy, building.content_faces) + min(entertainers, building.content_faces)) * 10
    if building.culture > 0:
        center = game.world.tile_at(city.x, city.y)
        if center is None:
            raise ValueError('City is outside the map')
        owners = {other.id: other.owner for other in game.cities}
        unclaimed = foreign = 0
        for tile in within_rank(game.world, center, rules.workable_rank):
            owner = owners.get(game.ownership.get((tile.x, tile.y), -1))
            if owner is None:
                unclaimed += 1
            elif owner != city.owner:
                foreign += 1
        culture = culture_rates(game.cities, game.players, game.world, rules, game.year)[city.id]
        score += building.culture * (unclaimed + foreign * 3) / (1 if culture == 0 else 2)
    if flags & E.VETERAN_GROUND_UNITS:
        score += (city.size // 5) * (3 if at_war else 1)
    cost = city_building_cost(game, city, building)
    turns = production_turns(cost, city.shields_stored, production.useful)
    # Preserve the legacy integer division of the completion-time penalty.
    score -= (2147483647 if turns is None else turns) // (1 if expanding else 2)
    score -= building.maintenance_cost
    if not expanding and not at_war:
        score += 20
    if weak_economy(player):
        score -= 10 * building.maintenance_cost
    return score


def worker_production_types(game: GameState) -> frozenset[int]:
    return frozenset(index for index, kind in enumerate(game.scenario.rules.units) if is_worker_prototype(kind))
