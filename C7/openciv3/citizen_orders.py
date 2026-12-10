"""Manual resident assignments with ownership and exclusive-tile checks."""
from dataclasses import dataclass, replace

from .building_effects import effective_buildings
from .cities import City, Resident
from .citizen_moods import recalculate_all_moods_state, recalculate_moods, recalculate_moods_state
from .city_economy import city_tile_yields
from .corruption import corruption_levels
from .game_state import GameState
from .hydrology import Hydrology, river_edges
from .trade_network import TradeNetwork
from .world import Tile
from .yields import tile_assignment_score, tile_yield
from .world_grid import within_rank


@dataclass(frozen=True)
class CitizenAssignment:
    citizen_type: int
    tile: tuple[int, int] | None


def known_specialists(game: GameState, city: City) -> tuple[int, ...]:
    player = game.players[city.owner]
    kinds = game.scenario.rules.citizens
    unlocked = tuple(index for index, kind in enumerate(kinds) if not kind.default_citizen
                     and (kind.prerequisite < 0 or kind.prerequisite in player.known_technologies))
    if not game.uses_village_economy(city):
        return unlocked
    available = tuple(index for index in unlocked if kinds[index].taxes > 0 or kinds[index].luxuries > 0
                      or (kinds[index].research == 0 and kinds[index].construction == 0))
    # Custom rules can have only science specialists. Keep a fallback when a
    # citizen has no available tile, with their science yield still suppressed.
    return available or unlocked


def workable_tiles(game: GameState, city: City) -> tuple[Tile, ...]:
    center = game.world.tile_at(city.x, city.y)
    if center is None:
        raise ValueError('City is outside the map')
    owners = {other.id: other.owner for other in game.cities}
    centers = {(other.x, other.y) for other in game.cities}
    return tuple(tile for tile in within_rank(game.world, center, game.scenario.rules.workable_rank)
                 if (point := (tile.x, tile.y)) not in centers
                 and owners.get(game.ownership.get(point, -1)) == city.owner)


def assignments(game: GameState, city: City, resident: Resident) -> tuple[CitizenAssignment, ...]:
    index = next((index for index, other in enumerate(city.residents) if other is resident), -1)
    return assignments_at(game, city, index)


def assignments_at(game: GameState, city: City, resident_index: int) -> tuple[CitizenAssignment, ...]:
    if not any(other.id == city.id for other in game.cities) or not 0 <= resident_index < len(city.residents):
        raise ValueError('City or resident no longer exists')
    choices = tuple(CitizenAssignment(index, None) for index in known_specialists(game, city))
    default = next((index for index, kind in enumerate(game.scenario.rules.citizens) if kind.default_citizen), None)
    if default is None:
        return choices
    occupied: set[tuple[int, int]] = set()
    for other_city in game.cities:
        for index, resident in enumerate(other_city.residents):
            if other_city.id == city.id and index == resident_index:
                continue
            if resident.tile_worked is not None:
                occupied.add(resident.tile_worked)
    return (*choices, *(CitizenAssignment(default, (tile.x, tile.y)) for tile in workable_tiles(game, city)
                        if (tile.x, tile.y) not in occupied))


def assign_citizen_at_state(game: GameState, city: City, resident_index: int, choice: CitizenAssignment) -> GameState:
    if choice not in assignments_at(game, city, resident_index):
        raise ValueError('This resident assignment is no longer available')
    city.residents[resident_index].citizen_type = choice.citizen_type
    city.residents[resident_index].tile_worked = choice.tile
    city_index = next(index for index, candidate in enumerate(game.cities) if candidate.id == city.id)
    game.cities[city_index] = city
    return recalculate_all_moods_state(game)


def assign_citizen_state(game: GameState, city: City, resident: Resident, choice: CitizenAssignment) -> GameState:
    index = next((index for index, other in enumerate(city.residents) if other is resident), -1)
    return assign_citizen_at_state(game, city, index, choice)


def assign_citizen(game: GameState, city: City, resident: Resident, choice: CitizenAssignment) -> None:
    assign_citizen_state(game, city, resident, choice)


def assign_city_tile_state(game: GameState, city: City, point: tuple[int, int]) -> GameState:
    tile = game.world.tile_at(*point)
    if tile is None:
        return game
    point = tile.x, tile.y
    if point == (city.x, city.y):
        hydro = Hydrology.from_world(game.world)
        corruption = corruption_levels(game)[city.id]
        luxuries = TradeNetwork(game, owner=city.owner).luxury_count(city)
        city = reassign_city_citizens(game, city, corruption=corruption, luxury_count=luxuries, hydro=hydro)
        city_index = next(index for index, candidate in enumerate(game.cities) if candidate.id == city.id)
        game.cities[city_index] = city
        return game
    available = workable_tiles(game, city)
    if tile not in available or any(other.tile_worked == point for neighbor in game.cities
                                    if neighbor.id != city.id for other in neighbor.residents):
        return game
    for index, resident in enumerate(city.residents):
        if resident.tile_worked == point:
            specialists = known_specialists(game, city)
            if not specialists:
                raise ValueError('No specialist is available in this city')
            return assign_citizen_at_state(game, city, index, CitizenAssignment(specialists[0], None))

    rules = game.scenario.rules
    default = next(index for index, kind in enumerate(rules.citizens) if kind.default_citizen)
    player, world = game.players[city.owner], game.world
    village = game.uses_village_economy(city)
    civilization = game.scenario.civilizations[city.owner]
    buildings = [rules.buildings[item.building]
                 for item in effective_buildings(city, game.cities, game.players, world, rules)]

    def worked_yield(resident: Resident) -> int:
        worked = world.tile_at(*resident.tile_worked) if resident.tile_worked is not None else None
        if worked is None:
            return 0
        value = tile_yield(worked, player, civilization, rules, city_buildings=buildings,
                           river=bool(river_edges(world, worked)), for_village=village)
        return value.food + value.shields + value.commerce

    worst = min(range(len(city.residents)), key=lambda index: worked_yield(city.residents[index]))
    return assign_citizen_at_state(game, city, worst, CitizenAssignment(default, point))


def assign_city_tile(game: GameState, city: City, point: tuple[int, int]) -> None:
    assign_city_tile_state(game, city, point)


def reassign_city_citizens(game: GameState, city: City, *, corruption: float,
                           luxury_count: int, hydro: Hydrology) -> City:
    """Rebuild assignments one citizen at a time, retaining nationalities."""
    world, rules = game.world, game.scenario.rules
    player = game.players[city.owner]
    civilization = game.scenario.civilizations[city.owner]
    village = game.uses_village_economy(city)
    default = next(index for index, kind in enumerate(rules.citizens) if kind.default_citizen)
    specialists = known_specialists(game, city)
    entertainer = max(specialists, key=lambda index: rules.citizens[index].luxuries, default=None)
    occupied = {other.tile_worked for neighbor in game.cities if neighbor.id != city.id for other in neighbor.residents}
    buildings = [rules.buildings[item.building]
                 for item in effective_buildings(city, game.cities, game.players, world, rules)]
    candidates = {(tile.x, tile.y): tile_yield(tile, player, civilization, rules, city_buildings=buildings,
                                              river=bool(river_edges(world, tile)), for_village=village)
                  for tile in workable_tiles(game, city) if (tile.x, tile.y) not in occupied}
    draft = replace(city, residents=[])
    for original in city.residents:
        resident = replace(original, citizen_type=default, tile_worked=None)
        draft.residents.append(resident)
        target_food = draft.size * rules.food_per_citizen + 2 - city_tile_yields(game, draft, hydro).food
        best = max(candidates, key=lambda point: tile_assignment_score(candidates[point], target_food), default=None)
        if best is not None and tile_assignment_score(candidates[best], target_food) > 0:
            resident.tile_worked = best
        elif specialists:
            resident.citizen_type = specialists[0]
        else:
            raise ValueError('No workable tile or specialist is available in this city')
        draft.residents[-1] = resident
        unhappy = recalculate_moods(game, draft, corruption, luxury_count, hydro)
        if unhappy and entertainer is not None and not village:
            resident.citizen_type = entertainer
            resident.tile_worked = None
        if resident.tile_worked is not None:
            del candidates[resident.tile_worked]
        draft.residents[-1] = resident
    city.residents = draft.residents
    city, _ = recalculate_moods_state(game, city, corruption, luxury_count, hydro)
    return city
