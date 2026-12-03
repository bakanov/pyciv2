"""Distance and rank corruption using the existing engine's rules."""
from .binary import single_precision
from .building_effects import effective_buildings
from .building_rules import BuildingEffect
from .game_state import GameState
from strategy.grid_geometry import rank_distance


def corruption_fraction(distance: float, max_distance: float, rank: int, city_count: int,
                        government: int, adjusted_optimum: int, reducers: int, wonders: int) -> float:
    if max_distance <= 0 or government not in range(7):
        raise ValueError('Invalid map size or government corruption type')
    if government == 5:
        distance = single_precision(max_distance / 4)
        rank = city_count // 2
    government_factor = float((0.75, 1, 1, 1.5, 1, 1, 0)[government])
    # C# rounds each float operation before the next one, including the cap.
    capped_distance = min(single_precision(government_factor * 1.25 * distance), max_distance)
    adjusted_distance = single_precision(single_precision(0.5 ** reducers) * capped_distance)
    distance_part = single_precision(adjusted_distance / max_distance)
    optimum = max(1.0, single_precision(adjusted_optimum + 0.25 * reducers))
    rank_numerator = rank if rank < optimum else single_precision(2 * rank - optimum)
    rank_part = single_precision(rank_numerator / (2 * optimum))
    reducer_discount = single_precision(single_precision(0.1) * reducers)
    wonder_discount = single_precision(single_precision(0.7) * wonders)
    total_discount = single_precision(reducer_discount + wonder_discount)
    maximum = max(0.0, single_precision(single_precision(0.9) - total_discount))
    return min(maximum, max(0.0, single_precision(distance_part + rank_part)))


def adjusted_optimal_cities(game: GameState, owner: int, *, government: int | None = None) -> int:
    size = game.scenario.world_size
    if size is None:
        raise ValueError('Adjusted city limit requires world-size rules')
    rules = game.scenario.rules
    index = game.players[owner].government if government is None else government
    corruption = rules.governments[index].corruption
    if corruption not in range(7):
        raise ValueError('Invalid government corruption type')
    wonders = sum(bool(rules.buildings[item.building].effects & BuildingEffect.FORBIDDEN_PALACE)
                  for city in game.cities if city.owner == owner for item in city.buildings)
    factor = single_precision((0.1, 0.1, 0, 0, 0, 2, 0)[corruption])
    wonder_factor = 3.0 if corruption == 5 else 0.375
    # Preserve the original engine's missing commercial-trait modifier.
    percent = game.scenario.difficulties[game.difficulty].optimal_cities_percent
    scaled_limit = single_precision(size.optimal_cities * percent / 100)
    modifier = single_precision(single_precision(1 + factor) + single_precision(wonder_factor * wonders))
    return int(single_precision(scaled_limit * modifier))


def corruption_levels(game: GameState, *, owner: int | None = None) -> dict[int, float]:
    size = game.scenario.world_size
    if size is None:
        raise ValueError('Corruption calculation requires selected world-size rules')
    rules = game.scenario.rules
    result: dict[int, float] = {}
    players = game.players if owner is None else [game.players[owner]]
    for player in players:
        cities = [city for city in game.cities if city.owner == player.civilization]
        if not cities:
            continue
        government = rules.governments[player.government].corruption
        if government not in range(7):
            raise ValueError('Invalid government corruption type')
        def wonder_count(city_id: int) -> int:
            return sum(bool(rules.buildings[item.building].effects & BuildingEffect.FORBIDDEN_PALACE)
                       for city in cities if city.id == city_id for item in city.buildings)
        capital = next((city for city in cities if city.capital), cities[0])
        palaces = [city for city in cities if city.capital or wonder_count(city.id)]
        if not any(city.capital for city in cities):
            palaces.append(cities[0])
        optimum = adjusted_optimal_cities(game, player.civilization)
        def distance(first: tuple[int, int], second: tuple[int, int]) -> int:
            a, b = game.world.tile_at(*first), game.world.tile_at(*second)
            if a is None or b is None:
                raise ValueError('Corruption city lies outside the map')
            return rank_distance(game.world, a, b)
        ordered = sorted(cities, key=lambda city: distance((city.x, city.y), (capital.x, capital.y)))
        for rank, city in enumerate(ordered):
            buildings = effective_buildings(city, game.cities, game.players, game.world, rules)
            reducers = sum(bool(rules.buildings[item.building].effects & BuildingEffect.REDUCES_CORRUPTION)
                           for item in buildings)
            local_wonders = sum(bool(rules.buildings[item.building].effects & BuildingEffect.FORBIDDEN_PALACE)
                                for item in buildings)
            nearest = min(distance((city.x, city.y), (palace.x, palace.y)) for palace in palaces)
            result[city.id] = corruption_fraction(nearest, (game.world.width + game.world.height) // 4,
                rank, len(cities), government, optimum, reducers, local_wonders)
    return result
