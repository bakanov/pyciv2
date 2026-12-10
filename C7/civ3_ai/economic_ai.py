"""AI slider allocation and food-aware citizen reassignment."""

from dataclasses import replace

from openciv3.citizen_moods import recalculate_moods_state
from openciv3.citizen_orders import reassign_city_citizens
from openciv3.cities import City
from openciv3.city_economy import city_commerce, city_food
from openciv3.corruption import corruption_levels
from openciv3.game_state import GameState
from openciv3.hydrology import Hydrology
from openciv3.player_economy import loan_payment_due, player_commerce
from openciv3.players import Player
from openciv3.trade_network import TradeNetwork
from .production_ai import PRODUCTION_RESERVE_TURNS, recovery_production_reserve


def budget_is_tolerable(game: GameState, player: Player, *, saving_for_production: bool = False) -> bool:
    income = player_commerce(game, player).net_gold
    payment = loan_payment_due(game, player.civilization)
    if saving_for_production:
        return income > payment
    if payment:
        return income >= payment
    if game.diplomacy.experimental and player.era == 0 and income == 0:
        return True
    return income > 0 or income > -player.gold * 0.1


def _assign_early_scientist(game: GameState, player: Player, city_indices: list[int],
                            corruption: dict[int, float], luxuries: dict[int, int], hydro: Hydrology) -> GameState:
    """Keep science moving in a low-commerce empire with an unlocked specialist."""
    rules = game.scenario.rules
    if player.researching is None or rules.governments[player.government].transition_type:
        return game
    scientists = [index for index, kind in enumerate(rules.citizens)
                  if not kind.default_citizen and kind.research > 0
                  and (kind.prerequisite < 0 or kind.prerequisite in player.known_technologies)]
    if not scientists:
        return game
    specialist = max(scientists, key=lambda index: rules.citizens[index].research)
    budget = player_commerce(game, player, hydro=hydro)
    if budget.beakers >= rules.citizens[specialist].research:
        return game
    payment = loan_payment_due(game, player.civilization)
    income_floor = payment if payment else min(1, budget.net_gold)
    best: tuple[tuple[int, int, int], int, City] | None = None
    for index in city_indices:
        city = game.cities[index]
        if city.size <= 1 or city.disorder or game.uses_village_economy(city):
            continue
        spoiled = corruption[city.id]
        food = city_food(game, city, hydro)
        income = city_commerce(game, city, spoiled, hydro)
        for slot, worker in enumerate(city.residents):
            if worker.tile_worked is None:
                continue
            residents = [replace(resident) for resident in city.residents]
            residents[slot] = replace(worker, citizen_type=specialist, tile_worked=None)
            draft = replace(city, residents=residents)
            surplus = city_food(game, draft, hydro).surplus
            if surplus < min(1, max(0, food.surplus)):
                continue
            revised = city_commerce(game, draft, spoiled, hydro)
            gain = revised.beakers - income.beakers
            gold = budget.net_gold + revised.taxes + revised.wealth - income.taxes - income.wealth
            if gain <= 0 or gold < income_floor:
                continue
            rank = (gain, gold, surplus - food.surplus)
            if best is not None and rank <= best[0]:
                continue
            draft, unrest = recalculate_moods_state(game, draft, spoiled, luxuries[city.id], hydro)
            if not unrest:
                best = (rank, index, draft)
    if best is not None:
        _, index, draft = best
        game.cities[index] = draft
    return game


def adjust_sliders(game: GameState, player: Player, *, automated_human: bool = False,
                   reserve_gold: int | None = None, recovery: bool = False) -> GameState:
    if (game.is_human_controlled(player) and not automated_human) or player.barbarian:
        raise ValueError('Automatic sliders require a nonhuman civilization')
    owner = player.civilization
    city_indices = [index for index, city in enumerate(game.cities) if city.owner == owner]
    riot_city_indices = [index for index in city_indices if not game.cities[index].is_village]
    corruption = corruption_levels(game)
    hydro = Hydrology.from_world(game.world)
    network = TradeNetwork(game, owner=owner)
    luxuries = {city.id: network.luxury_count(city) for city in game.cities if city.owner == owner}
    player.science_rate = 0
    player.luxury_rate = 0
    player.tax_rate = 10
    while True:
        game.players[owner] = player
        unhappy = 0
        for index in riot_city_indices:
            city = game.cities[index]
            city, disorder = recalculate_moods_state(game, city, corruption[city.id], luxuries[city.id], hydro)
            game.cities[index] = city
            unhappy += 1 if disorder else 0
        if unhappy <= len(riot_city_indices) * 0.1 or player.luxury_rate >= 5:
            break
        player.luxury_rate += 1
        player.tax_rate -= 1
    for index in city_indices:
        city = game.cities[index]
        city = reassign_city_citizens(game, city, corruption=corruption[city.id],
                                      luxury_count=luxuries[city.id], hydro=hydro)
        game.cities[index] = city
    player.science_rate = 10 - player.luxury_rate
    player.tax_rate = 0
    game.players[owner] = player
    government = game.scenario.rules.governments[player.government]
    # Idle industries need enough cash to fund a new unit once Wealth stops.
    idle = bool(city_indices) and all(game.cities[index].producing_inflow is not None for index in city_indices)
    saving = idle and not recovery and government.free_units != -1 and player.gold < government.unit_cost * PRODUCTION_RESERVE_TURNS
    target = reserve_gold or 0
    if recovery and idle:
        taxes = player_commerce(game, player, hydro=hydro, science_rate=0)
        if taxes.net_gold > loan_payment_due(game, owner):
            target = max(target, recovery_production_reserve(game, game.cities[city_indices[0]], hydro))
    minimum = max(1, (target - player.gold) // 8) if target > player.gold else 0
    while player.science_rate > 0 and (
            not budget_is_tolerable(game, player, saving_for_production=saving)
            or (minimum > 0 and player_commerce(game, player, hydro=hydro).net_gold - loan_payment_due(game, owner) < minimum)):
        player.science_rate -= 1
        player.tax_rate += 1
        game.players[owner] = player
    if game.diplomacy.experimental and player.era == 0:
        game = _assign_early_scientist(game, player, city_indices, corruption, luxuries, hydro)
    return game
