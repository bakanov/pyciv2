"""Production policy evaluated from legal city options and current priorities.

Eligibility is always decided by production rules. This module ranks the
resulting units, buildings, and recurring outputs using worker needs, expansion
pressure, defenses, and current effects. Expansion status comes from settler
planning rather than assumptions; the returned choice is applied by city rules.
"""
from openciv3.building_effects import building_culture_rate, effective_buildings
from openciv3.building_rules import BuildingEffect as E
from openciv3.cities import CITY_FOUNDING_LIMIT, City, CitizenMood
from openciv3.city_economy import CityProduction, city_commerce, city_food, city_production, production_turns
from openciv3.city_growth import forecast_growth
from openciv3.corruption import corruption_levels
from .combat_ai import is_naval_combat_prototype, plan_combat
from .explorer_ai import plan_exploration
from openciv3.game_state import GameState
from strategy.grid_geometry import distance
from openciv3.world_grid import within_rank
from openciv3.hydrology import Hydrology, is_water
from openciv3.naval_risk import movement_allowance
from openciv3.players import Player
from openciv3.production_cost import city_building_cost, city_unit_cost
from openciv3.trade_network import TradeNetwork
from openciv3.player_economy import loan_payment_due, player_commerce, unit_support
from openciv3.unit_entry import can_defend_on_land, can_escort_settler
from openciv3.unit_rules import UnitAbility, UnitOrder, UnitDomain
from openciv3.units import Unit
from openciv3.world import Overlay
from dataclasses import dataclass
from random import Random
from typing import Literal
from openciv3.production_eligibility import can_train, can_build
from .settler_locations import settlement_scores, count_open_sites
from .treasure_ai import is_treasure_transport, replacement_treasure_transport
from .war_strategy import at_civilization_war, military_prototype
from openciv3.inflows import Inflow, WealthRule
from openciv3.unit_missions import reserved_settlements as mission_reservations
from openciv3.worker_rules import is_worker_prototype


UNAVAILABLE_SCORE: float = -1e300
NAVAL_REINFORCEMENT_RANGE = 6
PRODUCTION_RESERVE_TURNS = 10
RECOVERY_RESERVE_TURNS = 14
PRODUCTION_REVIEW_INTERVAL = 4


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


@dataclass(frozen=True)
class ProductionBudget:
    balance: int
    treasury: int
    support_slots: int
    unit_upkeep: int

    def limit(self, keeping: bool, recovery: bool) -> int:
        runway = PRODUCTION_REVIEW_INTERVAL if keeping else (RECOVERY_RESERVE_TURNS if recovery else PRODUCTION_RESERVE_TURNS)
        return self.balance + self.treasury // runway

    def unit_expense(self, requiring_support: int) -> int:
        return max(0, requiring_support - self.support_slots) * self.unit_upkeep


def _production_budget(game: GameState, city: City, corruption: float, hydro: Hydrology,
                       *, recovery: bool) -> ProductionBudget:
    rules = game.scenario.rules
    player = game.players[city.owner]
    support = unit_support(game, player)
    government = rules.governments[player.government]
    tax = player_commerce(game, player, hydro=hydro, science_rate=0)
    balance = tax.net_gold - loan_payment_due(game, city.owner)
    if recovery:
        balance -= tax.wealth
    elif city.producing_inflow == Inflow.WEALTH:
        balance -= city_commerce(game, city, corruption, hydro).wealth
    slots = upkeep = 0
    if government.free_units != -1:
        queued = sum(other.owner == city.owner and other.id != city.id and other.producing_unit is not None
                     and rules.units[other.producing_unit].require_support for other in game.cities)
        balance -= max(0, support.total + queued - support.allowed) * government.unit_cost - support.cost
        slots = max(0, support.allowed - support.total - queued)
        upkeep = government.unit_cost
    return ProductionBudget(balance, player.gold, slots, upkeep)


def recovery_can_queue(game: GameState, city: City, choice: ProductionChoice, *, protecting_expansion: bool = False) -> bool:
    """Recheck a forecast's production order against the current treasury."""
    index = choice.index
    if index is None:
        return True
    rules = game.scenario.rules
    training = choice.kind == 'unit'
    keeping = index == (city.producing_unit if training else city.producing_building)
    if not keeping and recovery_preserve_guard_order(game, city) and not (training and _is_land_guard(game, index)):
        return False
    support = int(rules.units[index].require_support) if training else 0
    maintenance = 0 if training else rules.buildings[index].maintenance_cost
    if support == 0 and maintenance <= 0:
        return True
    # Recovery budgets exclude all Wealth, so local corruption is already
    # accounted for in the tax projection and needs no separate calculation.
    finances = _production_budget(game, city, 0, Hydrology.from_world(game.world), recovery=True)
    expense = maintenance + finances.unit_expense(support)
    if training and expense > 0 and not keeping and not protecting_expansion and military_prototype(rules.units[index]):
        if finances.balance <= expense and not _urgent_defense(game, city, _defenders(game, city)):
            return False
    return expense <= 0 or expense <= finances.limit(keeping, True)


def recovery_production_reserve(game: GameState, city: City, hydro: Hydrology) -> int:
    """Use the production threshold when setting the treasury's savings target."""
    finances = _production_budget(game, city, 0, hydro, recovery=True)
    return max(0, finances.unit_expense(1) - finances.balance) * RECOVERY_RESERVE_TURNS


def _defenders(game: GameState, city: City) -> list[Unit]:
    return [other for other in game.units if other.owner == city.owner and (other.x, other.y) == (city.x, city.y)
            and other.escorting is None and can_defend_on_land(game, other)]


def _is_land_guard(game: GameState, index: int) -> bool:
    kind = game.scenario.rules.units[index]
    return kind.domain == UnitDomain.LAND and kind.defense > 0 and military_prototype(kind)


def recovery_preserve_guard_order(game: GameState, city: City) -> bool:
    return city.producing_unit is not None and _is_land_guard(game, city.producing_unit) and not _defenders(game, city)


def _waiting_for_escort(game: GameState, city: City) -> bool:
    return any(unit.owner == city.owner and (unit.x, unit.y) == (city.x, city.y)
               and unit.settler_mission is not None and unit.settler_mission.goal == 'build_city'
               and unit.settler_mission.escort is None for unit in game.units)


def _has_spare_escort(game: GameState, defenders: list[Unit]) -> bool:
    return len(defenders) >= 2 and any(can_escort_settler(game, unit) for unit in defenders)


def _urgent_defense(game: GameState, city: City, defenders: list[Unit]) -> bool:
    return (not defenders or (_waiting_for_escort(game, city) and not _has_spare_escort(game, defenders))
            or at_civilization_war(game, city.owner))


def _review_score(score: float, keeping_order: bool, cost: int, stored: int, shields: int) -> float:
    if keeping_order:
        return score + 4
    # A cheaper order can use only its own cost. Wealth consumes the whole bank.
    return score - max(0, stored - cost) / max(1, shields)


def _can_spend_population(game: GameState, city: City, population_cost: int, turns: int | None,
                          hydro: Hydrology) -> bool:
    if population_cost < city.size:
        return True
    if population_cost > city.size or turns is None:
        return False
    growth = forecast_growth(game, city, city_food(game, city, hydro), hydro).turns
    return growth is not None and 1 <= growth <= turns


def choose_production(game: GameState, city: City, corruption: float, *, rng: Random,
                      worker_types: frozenset[int],
                      reserved_settlements: frozenset[tuple[int, int]] | None = None,
                      unescorted_settler: bool = False, hydro: Hydrology | None = None,
                      founding_settler: int | None = None,
                      military_share: float | None = None,
                      reviewing: bool = False, recovery: bool = False) -> ProductionChoice:
    """Rank legal targets with legacy 90–109% random score variation.

    The caller supplies this player's actual mission state and persistent RNG.
    Selection is read-only; apply the returned choice after the caller commits.
    A scheduled review compares progress and current priorities without rerolling scores.
    """
    if city.is_village:
        return ProductionChoice('wealth', None, 0)
    rules = game.scenario.rules
    player = game.players[city.owner]
    automated = not game.is_human_controlled(player) and not player.barbarian
    founding_village = game.plans_village(city.owner)
    if reserved_settlements is None:
        reserved_settlements = mission_reservations(game, city.owner)
    unescorted = unescorted_settler or _waiting_for_escort(game, city)
    network = TradeNetwork(game, owner=city.owner)
    if hydro is None:
        hydro = Hydrology.from_world(game.world)
    units = [index for index in range(len(rules.units)) if can_train(game, city, index, network=network)]
    buildings = [index for index in range(len(rules.buildings)) if can_build(game, city, index, network=network, hydro=hydro)]
    cities = sum(other.owner == city.owner for other in game.cities)
    open_sites = 0
    # Small empires already count as expanding. Only a settler can use the site count then.
    if ((not founding_village and cities >= CITY_FOUNDING_LIMIT)
            or any(rules.units[index].orders & UnitOrder.BUILD_CITY for index in units)):
        sites = settlement_scores(game, player, (city.x, city.y), reserved=reserved_settlements)
        open_sites = count_open_sites(game, sites)
    expanding = not founding_village and (cities < CITY_FOUNDING_LIMIT or open_sites > cities * 2)
    production = city_production(game, city, corruption, hydro) if units or buildings else None
    shields = production.useful if production is not None else 0
    if reviewing and shields == 0:
        # A temporary loss of shields is not a reason to clear a valid queue.
        if city.producing_unit is not None and city.producing_unit in units:
            return ProductionChoice('unit', city.producing_unit, 0)
        if city.producing_building is not None and city.producing_building in buildings:
            return ProductionChoice('building', city.producing_building, 0)
    best_attack = max((rules.units[index].attack for index in units), default=0)
    best_defense = max((rules.units[index].defense for index in units), default=0)
    finances = _production_budget(game, city, corruption, hydro, recovery=recovery) if automated else None
    upkeep_budget = finances.limit(False, recovery) if finances is not None else None
    continuation_budget = finances.limit(True, recovery) if finances is not None else None
    extra_support = finances.unit_expense(1) if finances is not None else 0
    choices: list[ProductionChoice] = []
    food_surplus = city_food(game, city, hydro).surplus if recovery else 0
    commerce = city_commerce(game, city, corruption, hydro) if recovery else None
    defenders = _defenders(game, city) if automated and shields > 0 else []
    spare_escort = _has_spare_escort(game, defenders)
    preparing_colony = (recovery and not founding_village and cities == 1 and city.size >= 2
                        and food_surplus > 0 and open_sites > 0
                        and any(rules.units[index].orders & UnitOrder.BUILD_CITY for index in units)
                        and not any(other.owner == city.owner and rules.units[other.prototype].orders & UnitOrder.BUILD_CITY
                                    and other.id != founding_settler for other in game.units))
    needs_escort = (unescorted or preparing_colony) and not spare_escort
    urgent_defense = not defenders or needs_escort or (recovery and at_civilization_war(game, city.owner))
    for index in units:
        score = score_unit(game, city, index, corruption, best_attack=best_attack, best_defense=best_defense,
            open_city_spots=open_sites, expanding=expanding, unescorted_settler=unescorted,
            worker_types=worker_types, network=network, hydro=hydro, founding_settler=founding_settler,
            production=production)
        jitter = 100 if reviewing else rng.randrange(90, 110)
        expense = extra_support if rules.units[index].require_support else 0
        keeping = reviewing and city.producing_unit == index
        budget = continuation_budget if keeping else upkeep_budget
        if score != UNAVAILABLE_SCORE and (budget is None or expense <= budget or (recovery and expense == 0)):
            if recovery:
                prototype = rules.units[index]
                if military_prototype(prototype):
                    if expense > 0 and not keeping and not urgent_defense and finances is not None and finances.balance <= expense:
                        continue
                    score -= 4 * expense
                elif prototype.orders & UnitOrder.BUILD_CITY and finances is not None:
                    # Consider the escort's support and preserve growing towns.
                    if preparing_colony and not spare_escort:
                        continue
                    needs_support = int(prototype.require_support) + int(not spare_escort)
                    expedition_cost = finances.unit_expense(needs_support)
                    if expedition_cost > 0 and budget is not None and expedition_cost > budget:
                        continue
                    score += 6 * (food_surplus > 0) - 5 * (food_surplus < 0)
                elif index in worker_types and food_surplus > 0:
                    score += 5
            if reviewing:
                cost = city_unit_cost(game, city, rules.units[index])
                score = _review_score(score, keeping, cost, city.shields_stored, shields)
            choices.append(ProductionChoice('unit', index, score * jitter / 100))
    for index in buildings:
        score = score_building(game, city, index, corruption, expanding=expanding, network=network, hydro=hydro,
                               production=production)
        jitter = 100 if reviewing else rng.randrange(90, 110)
        keeping = reviewing and city.producing_building == index
        budget = continuation_budget if keeping else upkeep_budget
        maintenance = rules.buildings[index].maintenance_cost
        if score != UNAVAILABLE_SCORE and (budget is None or maintenance <= budget or (recovery and maintenance <= 0)):
            if recovery and commerce is not None:
                building = rules.buildings[index]
                flags = building.effects
                score += 8 * min(3, max(0, food_surplus)) * bool(flags & E.DOUBLES_CITY_GROWTH_RATE)
                if building.commerce_bonus or flags & E.PLUS50_PERCENT_COMMERCE:
                    score += 5 * min(6, max(0, commerce.taxes - building.maintenance_cost))
                if building.research_bonus or flags & E.PLUS50_PERCENT_RESEARCH:
                    score += 4 * min(6, commerce.beakers)
                score -= 4 * max(0, building.maintenance_cost - commerce.taxes)
            if reviewing:
                cost = city_building_cost(game, city, rules.buildings[index])
                score = _review_score(score, keeping, cost, city.shields_stored, shields)
            choices.append(ProductionChoice('building', index, score * jitter / 100))
    wealth_rule = rules.global_rules[0].wealth
    if wealth_rule is not WealthRule.UNAVAILABLE:
        wealth = 100 - player.gold if wealth_rule is WealthRule.COMMERCE and weak_economy(player) else -1000
        if upkeep_budget is not None:
            wealth = 0 if wealth_rule is WealthRule.COMMERCE and expanding else -1000
        wealth_score = (_review_score(wealth, city.producing_inflow == Inflow.WEALTH, 0, city.shields_stored, shields)
                        if reviewing else wealth * rng.randrange(90, 110) / 100)
        choices.append(ProductionChoice('wealth', None, wealth_score))
    if automated and production is not None and production.useful > 0:
        if not defenders or needs_escort:
            reinforcements = [choice for choice in choices if choice.kind == 'unit' and choice.index is not None
                              and _is_land_guard(game, choice.index)
                              and (not defenders or not needs_escort or (rules.units[choice.index].movement > 0
                                   and not rules.units[choice.index].abilities & UnitAbility.IMMOBILE))]
            if reinforcements:
                return max(reinforcements, key=lambda choice: choice.score)
        # A first colony is worth taking longer to build than another scout.
        if cities == 1 and not founding_village and not at_civilization_war(game, city.owner) and not any(
                other.owner == city.owner and rules.units[other.prototype].orders & UnitOrder.BUILD_CITY
                and other.id != founding_settler for other in game.units):
            settlers = [choice for choice in choices if choice.kind == 'unit' and choice.index is not None
                        and rules.units[choice.index].orders & UnitOrder.BUILD_CITY]
            if settlers:
                return max(settlers, key=lambda choice: choice.score)
    transport = choose_treasure_transport(game, city, corruption, hydro=hydro, eligible=units, production=production)
    if transport is not None and _can_fund_reinforcement(game, city, transport, recovery, extra_support, upkeep_budget, continuation_budget):
        return transport
    warship = choose_naval_reinforcement(game, city, corruption, hydro=hydro, eligible=units, production=production)
    if warship is not None and _can_fund_reinforcement(game, city, warship, recovery, extra_support, upkeep_budget, continuation_budget):
        if military_share is None:
            return warship
        choices.append(warship)
    if military_share is not None and choices and production is not None:
        return _wartime_production(game, city, choices, production.useful, military_share, hydro)
    return max(choices, key=lambda choice: choice.score, default=ProductionChoice('idle', None, 0))


def _can_fund_reinforcement(game: GameState, city: City, choice: ProductionChoice, recovery: bool, support_cost: int,
                            start_budget: int | None, continuation_budget: int | None) -> bool:
    if not recovery or support_cost == 0 or choice.index is None:
        return True
    budget = continuation_budget if choice.index == city.producing_unit else start_budget
    return budget is None or not game.scenario.rules.units[choice.index].require_support or support_cost <= budget


def projected_shield_allocation(game: GameState, owner: int, hydro: Hydrology,
                                *, excluding_city: int | None = None) -> tuple[int, int]:
    corruption = corruption_levels(game, owner=owner)
    units = game.scenario.rules.units
    total = military = 0
    for city in game.cities:
        if city.owner != owner or city.id == excluding_city:
            continue
        shields = city_production(game, city, corruption[city.id], hydro).useful
        total += shields
        if city.producing_unit is not None and military_prototype(units[city.producing_unit]):
            military += shields
    return total, military


def _wartime_production(game: GameState, city: City, choices: list[ProductionChoice],
                        shields: int, military_share: float, hydro: Hydrology) -> ProductionChoice:
    units = game.scenario.rules.units
    if not any(unit.owner == city.owner and (unit.x, unit.y) == (city.x, city.y)
               and can_defend_on_land(game, unit) for unit in game.units):
        garrisons = [choice for choice in choices if choice.kind == 'unit' and choice.index is not None
                     and units[choice.index].domain == UnitDomain.LAND and units[choice.index].defense > 0
                     and military_prototype(units[choice.index])]
        if garrisons:
            return max(garrisons, key=lambda choice: choice.score)
    other_shields, other_military = projected_shield_allocation(game, city.owner, hydro, excluding_city=city.id)
    target = (other_shields + shields) * military_share

    best = choices[0]
    best_error = float('inf')
    for choice in choices:
        fighting = choice.kind == 'unit' and choice.index is not None and military_prototype(units[choice.index])
        committed = other_military + (shields if fighting else 0)
        error = abs(target - committed)
        if error < best_error or (error == best_error and choice.score > best.score):
            best, best_error = choice, error
    return best


def choose_treasure_transport(game: GameState, city: City, corruption: float, *, hydro: Hydrology,
                              eligible: list[int] | None = None,
                              production: CityProduction | None = None) -> ProductionChoice | None:
    """Prioritize a missing transport using the ordinary production costs and prerequisites."""
    if (city.is_village or game.is_human_controlled(game.players[city.owner]) or game.game_over
            or game.scenario.flag_capture_rules is None):
        return None
    center = game.world.tile_at(city.x, city.y)
    if center is None or not hydro.coastal(game.world, center):
        return None
    units = game.scenario.rules.units
    if eligible is None:
        network = TradeNetwork(game, owner=city.owner)
        eligible = [index for index, kind in enumerate(units)
                    if is_treasure_transport(kind) and can_train(game, city, index, network=network)]
    if production is None:
        production = city_production(game, city, corruption, hydro)
    construction: dict[int, int] = {}
    for index in eligible:
        kind = units[index]
        if is_treasure_transport(kind) and kind.population_cost < city.size:
            turns = production_turns(city_unit_cost(game, city, kind), city.shields_stored, production.useful)
            if turns is not None:
                construction[index] = turns
    transport = replacement_treasure_transport(game, city, construction)
    return None if transport is None else ProductionChoice('unit', transport, -construction[transport])


def choose_naval_reinforcement(game: GameState, city: City, corruption: float, *, hydro: Hydrology,
                               eligible: list[int] | None = None,
                               production: CityProduction | None = None) -> ProductionChoice | None:
    """Build a warship in a guarded port if nearby opponents outnumber its fleet."""
    player = game.players[city.owner]
    center = game.world.tile_at(city.x, city.y)
    if (game.is_human_controlled(player) or game.game_over or center is None
            or not hydro.coastal(game.world, center)):
        return None
    if not any(other.owner == city.owner and (other.x, other.y) == (city.x, city.y)
               and can_defend_on_land(game, other) for other in game.units):
        return None

    def nearby(tile_x: int, tile_y: int) -> bool:
        tile = game.world.tile_at(tile_x, tile_y)
        return tile is not None and distance(game.world, center, tile) <= NAVAL_REINFORCEMENT_RANGE

    rules = game.scenario.rules
    visible = game.visibility[city.owner].visible
    enemies = [(other.x, other.y) for other in game.units
               if other.owner != 0 and other.transported_by is None and other.hit_points > 0
               and rules.units[other.prototype].domain == UnitDomain.SEA
               and game.diplomacy.at_war(city.owner, other.owner)
               and (other.x, other.y) in visible and nearby(other.x, other.y)
               and (tile := game.world.tile_at(other.x, other.y)) is not None and is_water(tile)]
    if not enemies:
        return None
    carrying = {other.transported_by for other in game.units if other.transported_by is not None}
    available_ships = sum(other.owner == city.owner and other.id not in carrying and other.hit_points > 0
                          and other.transported_by is None and is_naval_combat_prototype(rules.units[other.prototype])
                          and nearby(other.x, other.y) for other in game.units)
    queued_ships = sum(other.owner == city.owner and other.id != city.id and other.producing_unit is not None
                       and is_naval_combat_prototype(rules.units[other.producing_unit]) and nearby(other.x, other.y)
                       for other in game.cities)
    if available_ships + queued_ships >= len(enemies):
        return None
    if eligible is None:
        network = TradeNetwork(game, owner=city.owner)
        eligible = [index for index, kind in enumerate(rules.units)
                    if is_naval_combat_prototype(kind) and can_train(game, city, index, network=network)]
    if production is None:
        production = city_production(game, city, corruption, hydro)
    targets = frozenset(enemies)
    candidates: list[ProductionChoice] = []
    for index in eligible:
        kind = rules.units[index]
        if not is_naval_combat_prototype(kind) or city.size <= kind.population_cost:
            continue
        turns = production_turns(city_unit_cost(game, city, kind), city.shields_stored, production.useful)
        if turns is None:
            continue
        ship = Unit(-1, index, city.owner, city.owner, kind.name, city.x, city.y, city.x, city.y,
                    rules.global_rules[0].default_unit_experience, 1, 0.0)
        ship.movement_remaining = float(movement_allowance(game, ship))
        attack = plan_combat(game, ship, max_distance=NAVAL_REINFORCEMENT_RANGE, target_points=targets)
        if attack is not None:
            score = (kind.attack + kind.defense) / (turns + attack.path.cost)
            candidates.append(ProductionChoice('unit', index, score))
    return max(candidates, key=lambda candidate: candidate.score, default=None)


def score_unit(game: GameState, city: City, index: int, corruption: float, *,
               best_attack: int, best_defense: int, open_city_spots: int,
               expanding: bool, unescorted_settler: bool,
               worker_types: frozenset[int], network: TradeNetwork | None = None,
               hydro: Hydrology | None = None, founding_settler: int | None = None,
               production: CityProduction | None = None) -> float:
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
    if production is None:
        production = city_production(game, city, corruption, hydro)
    cost = city_unit_cost(game, city, unit)
    turns = production_turns(cost, city.shields_stored, production.useful)
    turn_penalty = 2147483647 if turns is None else turns
    if not _can_spend_population(game, city, unit.population_cost, turns, hydro):
        return UNAVAILABLE_SCORE
    weight = 15 if at_war else 10
    population_penalty = 10 * unit.population_cost
    # Zero maxima contribute zero instead of the legacy 0/0 NaN.
    score: float = (unit.attack / best_attack if best_attack else 0.0) * weight
    score += (unit.defense / best_defense if best_defense else 0.0) * weight
    score -= turn_penalty + population_penalty
    if not at_war and not expanding:
        support = unit_support(game, player).cost
        score -= support // 2
        if weak_economy(player):
            score -= support * 2
    if unit.orders & UnitOrder.BUILD_CITY:
        settlers_building = sum(other.id != city.id and other.producing_unit is not None
                                and bool(rules.units[other.producing_unit].orders & UnitOrder.BUILD_CITY)
                                for other in own_cities)
        # Settlers with destinations already reserve their sites in settlement_scores.
        unassigned = sum(1 for other in game.units
                         if other.id != founding_settler and other.owner == city.owner
                         and other.hit_points > 0 and other.transported_by is None
                         and other.settler_mission is None and rules.units[other.prototype].orders & UnitOrder.BUILD_CITY
                         and (tile := game.world.tile_at(other.x, other.y)) is not None
                         and tile.continent == center.continent)
        if open_city_spots <= settlers_building + unassigned:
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
                   hydro: Hydrology | None = None, production: CityProduction | None = None) -> float:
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
    growth_bonus = 0
    if flags & E.ALLOWS_CITY_SIZE2 and city.size == limits.maximum_level1_city_size:
        growth_bonus += 50
    if flags & E.ALLOWS_CITY_SIZE3 and city.size == limits.maximum_level2_city_size:
        growth_bonus += 70
    if growth_bonus and city_food(game, city, hydro).surplus > 0:
        score += growth_bonus
    if game.harbor_trade is not None:
        from openciv3.building_rules import is_trade_harbor
        from openciv3.harbor_policy import policy_for
        from openciv3.harbor_routes import active_trade_buildings, is_harbor, is_market
        merchant = city.owner in game.harbor_trade.merchants
        market, harbor = active_trade_buildings(game, city)
        # Frequent customers and a complementary installation make a good
        # venue. High local corruption and wartime defense reduce its priority.
        peaceful = sum(not game.players[other].defeated and not game.diplomacy.at_war(city.owner, other)
                       for other in player.contacts if other != city.owner)
        hub = 4 * min(4, peaceful) + 2 * min(9, city.size) - 25 * corruption - 12 * at_war
        bonus = 0.0
        if is_market(building) and not market:
            bonus += (35 if merchant else 12) + hub + 25 * harbor
        if is_harbor(building) and not harbor:
            bonus += (30 if merchant else 12) + hub + 22 * market
        if merchant and is_trade_harbor(building):
            bonus += 8 + 5 * min(4, peaceful) + 22 * market
        if merchant and market and growth_bonus:
            bonus += 22 + max(0, hub)
        if merchant and market and flags & E.DOUBLES_CITY_GROWTH_RATE and harbor:
            bonus += 12 + min(12, 3 * peaceful)
        score += bonus * policy_for(game, city.owner).investment / 100
    if building.is_wall:
        score += 20 if at_war else 8
    if production is None:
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
        unclaimed = 0
        foreign = 0
        for tile in within_rank(game.world, center, rules.workable_rank):
            owner = owners.get(game.ownership.get((tile.x, tile.y), -1))
            if owner is None:
                unclaimed += 1
            elif owner != city.owner:
                foreign += 1
        buildings = effective_buildings(city, game.cities, game.players, game.world, rules)
        culture = building_culture_rate(buildings, rules, game.year)
        score += building.culture * (unclaimed + foreign * 3) / (1 if culture == 0 else 2)
    if flags & E.VETERAN_GROUND_UNITS:
        score += (city.size // 5) * (3 if at_war else 1)
    cost = city_building_cost(game, city, building)
    turns = production_turns(cost, city.shields_stored, production.useful)
    if not _can_spend_population(game, city, building.population_cost, turns, hydro):
        return UNAVAILABLE_SCORE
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
