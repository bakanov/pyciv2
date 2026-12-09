"""Prevent civil disorder through local citizen assignments."""
from dataclasses import replace

from .citizen_moods import laborer_moods, recalculate_moods_state
from .citizen_orders import known_specialists, reassign_city_citizens
from .cities import City, CitizenMood
from .city_economy import city_food, worked_tile_yields
from .corruption import corruption_levels
from .game_state import GameState
from .hydrology import Hydrology
from .rules import Yield
from .trade_network import TradeNetwork


def _unhappy_margin(game: GameState, city: City, corruption: float, luxuries: int, hydro: Hydrology) -> int:
    moods = laborer_moods(game, city, corruption, luxuries, hydro)
    return moods.count(CitizenMood.UNHAPPY) - moods.count(CitizenMood.HAPPY)


def plan_city_happiness(game: GameState, city: City, corruption: float, luxuries: int,
                        hydro: Hydrology) -> tuple[City, bool]:
    """Return a feasible assignment and whether disorder is still forecast."""
    if city.is_village:
        return city, False
    margin = _unhappy_margin(game, city, corruption, luxuries, hydro)
    if margin <= 0:
        return city, False
    rules = game.scenario.rules
    entertainer = max(known_specialists(game, city), key=lambda index: rules.citizens[index].luxuries, default=None)
    if entertainer is None:
        return city, True

    # Protect the food already feeding this city. Prefer using spare food and
    # changing as few jobs as possible before reconsidering all worked tiles.
    food = city_food(game, city, hydro)
    minimum_food = min(food.produced, food.consumed)
    spare_food = food.produced - minimum_food
    yields = {(tile.x, tile.y): value for tile, value in worked_tile_yields(game, city, hydro)}
    empty_yield = Yield(0, 0, 0)
    residents = list(city.residents)
    entertainer_luxuries = rules.citizens[entertainer].luxuries
    while margin > 0:
        chosen = -1
        best: tuple[int, int, int] | None = None
        next_margin = margin
        food_used = 0
        for index, resident in enumerate(residents):
            kind = rules.citizens[resident.citizen_type]
            if not kind.default_citizen and kind.luxuries >= entertainer_luxuries:
                continue
            point = resident.tile_worked
            value = yields.get(point, empty_yield) if point is not None else empty_yield
            if value.food > spare_food:
                continue
            residents[index] = replace(resident, citizen_type=entertainer, tile_worked=None)
            candidate = replace(city, residents=residents)
            remaining = _unhappy_margin(game, candidate, corruption, luxuries, hydro)
            residents[index] = resident
            if remaining >= margin:
                continue
            lost_output = value.food + value.shields + value.commerce + kind.taxes + kind.research + kind.construction
            score = (max(0, remaining), lost_output, value.food)
            if best is None or score < best:
                chosen, best, next_margin, food_used = index, score, remaining, value.food
        if chosen < 0:
            break
        residents[chosen] = replace(residents[chosen], citizen_type=entertainer, tile_worked=None)
        spare_food -= food_used
        margin = next_margin

    if margin <= 0:
        return replace(city, residents=residents), False

    reassigned = reassign_city_citizens(game, replace(city), corruption=corruption, luxury_count=luxuries, hydro=hydro)
    if (city_food(game, reassigned, hydro).produced >= minimum_food
            and _unhappy_margin(game, reassigned, corruption, luxuries, hydro) <= 0):
        return reassigned, False
    return city, True


def govern_city_happiness(game: GameState, city: City, corruption: float, luxuries: int,
                          hydro: Hydrology, *, enter_disorder: bool | None = None) -> City:
    planned, _ = plan_city_happiness(game, city, corruption, luxuries, hydro)
    city.residents = planned.residents
    updated, _ = recalculate_moods_state(game, city, corruption, luxuries, hydro, enter_disorder=enter_disorder)
    return updated


def govern_human_cities_state(game: GameState, owner: int) -> GameState:
    if not any(city.owner == owner and city.size > 0 for city in game.cities):
        return game
    corruption = corruption_levels(game, owner=owner)
    network = TradeNetwork(game, owner=owner)
    hydro = Hydrology.from_world(game.world)
    for index, city in enumerate(game.cities):
        if city.owner != owner or not city.size:
            continue
        fraction, luxuries = corruption[city.id], network.luxury_count(city)
        game.cities[index] = govern_city_happiness(game, city, fraction, luxuries, hydro)
    return game


def first_ungovernable_city(game: GameState, owner: int) -> City | None:
    """Forecast disorder after local relief and the coming round's expiries."""
    if not any(city.owner == owner and city.size > 0 for city in game.cities):
        return None
    next_turn = game.turn + 1
    # Revalidating leases at the forecast date can expire one. Keep that
    # simulated ledger separate until the player actually commits the turn.
    book = game.harbor_trade
    preview = replace(book, leases=book.leases.copy(), entries=book.entries.copy()) if book is not None else None
    upcoming = replace(game, cities=list(game.cities), turn=next_turn, harbor_trade=preview,
                       year=game.scenario.options.calendar.date(next_turn).year)
    corruption = corruption_levels(upcoming, owner=owner)
    network = TradeNetwork(upcoming, owner=owner)
    hydro = Hydrology.from_world(upcoming.world)
    for index, city in enumerate(upcoming.cities):
        if city.owner != owner or not city.size:
            continue
        forecast = replace(city, pop_rush_unhappiness_turns=max(0, city.pop_rush_unhappiness_turns - 1))
        planned, unhappy = plan_city_happiness(upcoming, forecast, corruption[city.id], network.luxury_count(city), hydro)
        if unhappy:
            return city
        upcoming.cities[index] = planned
    return None
