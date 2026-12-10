"""Initial citizen assignment using the existing food-aware tile scoring policy."""
from collections.abc import Mapping
from dataclasses import replace

from .building_effects import effective_buildings
from .cities import City
from .world_grid import within_rank
from .hydrology import Hydrology, river_edges
from .players import Player
from .scenario_model import ScenarioDefinition
from .world import Tile
from .yields import tile_assignment_score, tile_yield


def allocate_citizens(definition: ScenarioDefinition, cities: list[City], players: list[Player],
                      ownership: Mapping[tuple[int, int], int], *, workable_rank: int | None = None) -> None:
    allocate_citizens_result(definition, cities, players, ownership, workable_rank=workable_rank)
    return


def allocate_citizens_result(definition: ScenarioDefinition, cities: list[City], players: list[Player],
                             ownership: Mapping[tuple[int, int], int], *, workable_rank: int | None = None,
                             only_city: int | None = None, hydro: Hydrology | None = None,
                             legacy_village_yields: bool = False) -> list[City]:
    """Assign unplaced workers, reserving worked tiles and centers across all cities."""
    world = definition.world
    if world is None:
        raise ValueError("Citizen allocation requires a map")
    rules = definition.rules
    if workable_rank is None:
        workable_rank = rules.workable_rank
    if not cities:
        return cities
    if hydro is None:
        hydro = Hydrology.from_world(world)
    city_ids = {city.id: city for city in cities}
    centers = {(city.x, city.y) for city in cities}
    occupied = {resident.tile_worked for city in cities for resident in city.residents if resident.tile_worked is not None}
    targets: dict[int, list[tuple[int, City]]] = {}
    for city_index, city in enumerate(cities):
        if only_city is None or city.id == only_city:
            targets.setdefault(city.owner, []).append((city_index, city))
    for player in players:
        player_cities = targets.get(player.civilization)
        if not player_cities:
            continue
        civilization = definition.civilizations[player.civilization]
        specialists = [i for i, citizen in enumerate(rules.citizens) if not citizen.default_citizen
                       and (citizen.prerequisite < 0 or citizen.prerequisite in player.known_technologies)]
        for city_index, city in player_cities:
            center = world.tile_at(city.x, city.y)
            if center is None:
                raise ValueError("City is outside the map")
            village = city.is_village and not legacy_village_yields
            buildings = [rules.buildings[item.building] for item in effective_buildings(city, cities, players, world, rules)]
            food = tile_yield(center, player, civilization, rules, center=city,
                              freshwater=hydro.fresh_access(world, center), coastal=hydro.coastal(world, center),
                              city_buildings=buildings, river=bool(river_edges(world, center))).food
            for resident in city.residents:
                if resident.tile_worked is not None:
                    worked = world.tile_at(*resident.tile_worked)
                    if worked is None:
                        raise ValueError("Resident is working an invalid tile")
                    food += tile_yield(worked, player, civilization, rules, city_buildings=buildings,
                                       river=bool(river_edges(world, worked))).food
            candidates = [tile for tile in within_rank(world, center, workable_rank)
                          if (point := (tile.x, tile.y)) not in centers and point in ownership
                          and city_ids[ownership[point]].owner == city.owner]
            updated_residents = list(city.residents)
            for resident_index, resident in enumerate(updated_residents):
                if resident.tile_worked is not None or not rules.citizens[resident.citizen_type].default_citizen:
                    continue
                target_food = city.size * rules.food_per_citizen + 2 - food
                best: Tile | None = None
                best_score = 0.0
                best_food = 0
                for tile in candidates:
                    if (tile.x, tile.y) in occupied:
                        continue
                    value = tile_yield(tile, player, civilization, rules, city_buildings=buildings,
                                       river=bool(river_edges(world, tile)), for_village=village)
                    score = tile_assignment_score(value, target_food)
                    if score > best_score:
                        best, best_score = tile, score
                        best_food = value.food
                if best is None:
                    if not specialists:
                        raise ValueError(f"City {city.name} has no available tile or unlocked specialist")
                    resident.citizen_type = specialists[0]
                else:
                    resident.tile_worked = (best.x, best.y)
                    occupied.add(resident.tile_worked)
                    food += best_food
                updated_residents[resident_index] = resident
            cities[city_index] = replace(city, residents=updated_residents)
    return cities
