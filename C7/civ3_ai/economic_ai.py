"""AI slider allocation and food-aware citizen reassignment."""

from openciv3.citizen_moods import recalculate_moods_state
from openciv3.citizen_orders import reassign_city_citizens
from openciv3.corruption import corruption_levels
from openciv3.game_state import GameState
from openciv3.hydrology import Hydrology
from openciv3.player_economy import loan_payment_due, player_commerce
from openciv3.players import Player
from openciv3.trade_network import TradeNetwork


def budget_is_tolerable(game: GameState, player: Player) -> bool:
    income = player_commerce(game, player).net_gold
    if game.diplomacy.loans:
        payment = loan_payment_due(game, player.civilization)
        if payment:
            return income >= payment
    return income > 0 or income > -player.gold * 0.1


def adjust_sliders(game: GameState, player: Player, *, automated_human: bool = False) -> GameState:
    if (game.is_human_controlled(player) and not automated_human) or player.barbarian:
        raise ValueError('Automatic sliders require a nonhuman civilization')
    owner = player.civilization
    city_indices = [index for index, city in enumerate(game.cities) if city.owner == owner]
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
        for index in city_indices:
            city = game.cities[index]
            city, disorder = recalculate_moods_state(game, city, corruption[city.id], luxuries[city.id], hydro)
            game.cities[index] = city
            unhappy += 1 if disorder else 0
        if unhappy <= len(city_indices) * 0.1 or player.luxury_rate >= 5:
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
    while player.science_rate > 0 and not budget_is_tolerable(game, player):
        player.science_rate -= 1
        player.tax_rate += 1
        game.players[owner] = player
    return game
