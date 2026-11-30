"""AI slider allocation and food-aware citizen reassignment."""

from openciv3.cities import City
from openciv3.citizen_moods import recalculate_moods
from openciv3.city_economy import city_tile_yields
from openciv3.corruption import corruption_levels
from openciv3.game_state import GameState
from strategy.grid import within_rank
from openciv3.hydrology import Hydrology, river_edges
from openciv3.player_economy import player_commerce
from openciv3.players import Player
from openciv3.trade_network import TradeNetwork
from openciv3.world import Tile
from openciv3.yields import tile_assignment_score, tile_yield


def budget_is_tolerable(game: GameState, player: Player) -> bool:
    income = player_commerce(game, player).net_gold
    return income > 0 or income > -player.gold * 0.1


def reassign_city_citizens(game: GameState, city: City, *, corruption: float,
                           luxury_count: int, hydro: Hydrology) -> None:
    """Rebuild assignments one citizen at a time, retaining nationalities."""
    rules = game.scenario.rules
    player = game.players[city.owner]
    default = next((i for i, kind in enumerate(rules.citizens) if kind.default_citizen), None)
    specialists = [i for i, kind in enumerate(rules.citizens) if not kind.default_citizen
                   and (kind.prerequisite < 0 or kind.prerequisite in player.known_technologies)]
    if default is None or not specialists:
        raise ValueError('AI citizen management needs laborers and an unlocked specialist')
    entertainer = max(specialists, key=lambda index: rules.citizens[index].luxuries)
    center = game.world.tile_at(city.x, city.y)
    assert center is not None
    centers = {(other.x, other.y) for other in game.cities}
    occupied = {resident.tile_worked for other in game.cities if other.id != city.id for resident in other.residents if resident.tile_worked is not None}
    owned = {other.id for other in game.cities if other.owner == city.owner}
    candidates = [tile for tile in within_rank(game.world, center, rules.workable_rank)
                  if (tile.x, tile.y) not in centers and game.ownership.get((tile.x, tile.y)) in owned]
    residents = list(city.residents)
    desired_food = len(residents) * rules.food_per_citizen + 2
    for resident in residents:
        resident.tile_worked = None
        resident.citizen_type = default
    city.residents.clear()
    def resident_score(tile: Tile, target_food: int) -> float:
        value = tile_yield(tile, player, game.scenario.civilizations[city.owner], rules,
                           river=bool(river_edges(game.world, tile)))
        return tile_assignment_score(value, target_food)
    for resident in residents:
        city.residents.append(resident)
        food_target = desired_food - city_tile_yields(game, city, hydro).food
        available = [tile for tile in candidates if (tile.x, tile.y) not in occupied]
        best = max(available, key=lambda tile: resident_score(tile, food_target), default=None)
        if best is None or resident_score(best, food_target) <= 0:
            resident.citizen_type = specialists[0]
        else:
            resident.tile_worked = (best.x, best.y)
            occupied.add(resident.tile_worked)
        if recalculate_moods(game, city, corruption, luxury_count, hydro):
            target = resident
            if resident.tile_worked is not None:
                food_target = desired_food - city_tile_yields(game, city, hydro).food
                workers = [other for other in city.residents if other.tile_worked is not None]
                def worker_resident_score(index: int) -> float:
                    point = workers[index].tile_worked
                    assert point is not None
                    tile = game.world.tile_at(*point)
                    assert tile is not None
                    return resident_score(tile, food_target)
                target = workers[min(range(len(workers)), key=lambda index: worker_resident_score(index))]
            if target.tile_worked is not None:
                occupied.discard(target.tile_worked)
            target.tile_worked = None
            target.citizen_type = entertainer
    recalculate_moods(game, city, corruption, luxury_count, hydro)


def adjust_sliders(game: GameState, player: Player, *, automated_human: bool = False) -> None:
    if (player.human and not automated_human) or player.barbarian:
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
