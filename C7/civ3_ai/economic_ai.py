"""AI slider allocation and food-aware citizen reassignment."""

from openciv3.citizen_moods import recalculate_moods
from openciv3.citizen_orders import reassign_city_citizens
from openciv3.corruption import corruption_levels
from openciv3.game_state import GameState
from openciv3.hydrology import Hydrology
from openciv3.player_economy import player_commerce
from openciv3.players import Player
from openciv3.trade_network import TradeNetwork


def budget_is_tolerable(game: GameState, player: Player) -> bool:
    income = player_commerce(game, player).net_gold
    return income > 0 or income > -player.gold * 0.1


def adjust_sliders(game: GameState, player: Player, *, automated_human: bool = False) -> None:
    if (game.is_human_controlled(player) and not automated_human) or player.barbarian:
        raise ValueError('Automatic sliders require a nonhuman civilization')
    cities = [city for city in game.cities if city.owner == player.civilization]
    corruption, hydro, network = corruption_levels(game), Hydrology.from_world(game.world), TradeNetwork(game, owner=player.civilization)
    luxuries = {city.id: network.luxury_count(city) for city in cities}
    player.science_rate = player.luxury_rate = 0
    player.tax_rate = 10
    while True:
        unhappy = sum(recalculate_moods(game, city, corruption[city.id], luxuries[city.id], hydro) for city in cities)
        if unhappy <= len(cities) * 0.1 or player.luxury_rate >= 5:
            break
        player.luxury_rate += 1
        player.tax_rate -= 1
    for city in cities:
        reassign_city_citizens(game, city, corruption=corruption[city.id], luxury_count=luxuries[city.id], hydro=hydro)
    player.science_rate = 10 - player.luxury_rate
    player.tax_rate = 0
    while player.science_rate > 0 and not budget_is_tolerable(game, player):
        player.science_rate -= 1
        player.tax_rate += 1
