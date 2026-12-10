"""Culture accumulation and the ownership update triggered by expansion."""
from dataclasses import replace

from .borders import calculate_ownership, expansion_level
from .building_effects import building_culture_rate, culture_rates, effective_buildings
from .cities import City
from .citizen_allocation import allocate_citizens_result
from .game_state import GameState
from .visibility import update_visibility
from .world import Overlay


def refresh_ownership(game: GameState) -> None:
    refresh_ownership_state(game)
    return


def refresh_ownership_state(game: GameState, *, allocate_unassigned: bool = False) -> GameState:
    rates = culture_rates(game.cities, game.players, game.world, game.scenario.rules, game.year)
    game.ownership = calculate_ownership(game.world, game.cities, 13, rates)
    owners = {city.id: city.owner for city in game.cities}
    installations = Overlay.OUTPOST | Overlay.RADAR_TOWER | Overlay.AIRFIELD
    airfield_jobs = [job for job in game.scenario.rules.worker_jobs
                     if job.order.replace(' ', '') == 'BuildAirfield']
    changed = {}
    for point, city_id in game.ownership.items():
        tile = game.world.tile_at(*point)
        owner = owners[city_id]
        if (tile is None or not tile.overlays & installations
                or tile.installation_owner in (None, owner)):
            continue
        retain_airfield = bool(tile.overlays & Overlay.AIRFIELD) and any(
            job.prerequisite < 0 or job.prerequisite in game.players[owner].known_technologies
            for job in airfield_jobs)
        overlays = tile.overlays & ~installations
        if retain_airfield:
            overlays |= Overlay.AIRFIELD
        changed[point] = replace(tile, overlays=overlays, installation_owner=owner if retain_airfield else None)
    if changed:
        game.world = replace(game.world, tiles=tuple(
            changed.get((tile.x, tile.y), tile) for tile in game.world.tiles))
        game.scenario.world = game.world
    # Release plots claimed by a rival or occupied by a new city center.
    centers = {(city.x, city.y) for city in game.cities}
    displaced = False
    for city_index in range(len(game.cities)):
        city = game.cities[city_index]
        for resident_index in range(len(city.residents)):
            resident = city.residents[resident_index]
            if resident.tile_worked is None:
                continue
            owner_city = game.ownership.get(resident.tile_worked)
            if resident.tile_worked in centers or owner_city is None or owners[owner_city] != city.owner:
                resident.tile_worked = None
                city.residents[resident_index] = resident
                displaced = True
        game.cities[city_index] = city
    if displaced or allocate_unassigned:
        game.cities = allocate_citizens_result(game.scenario, game.cities, game.players, game.ownership,
                                              legacy_village_yields=game.legacy_village_yields)
    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                        game.ownership, game.visibility)
    return game


def advance_city_culture_state(game: GameState, city: City) -> tuple[City, bool]:
    """Accumulate owner culture and return whether the border level changed.

    Run before growth so newborn citizens can use newly acquired territory.
    Trade networks are fresh snapshots, so subsequent queries see new ownership.
    """
    before = expansion_level(city)
    rules = game.scenario.rules
    buildings = effective_buildings(city, game.cities, game.players, game.world, rules)
    rate = building_culture_rate(buildings, rules, game.year)
    for building_index in range(len(city.buildings)):
        # Building history uses base culture, while the city's culture includes
        # age multipliers. Virtual wonder grants have no persistent history.
        item = city.buildings[building_index]
        item.total_culture += rules.buildings[item.building].culture
        city.buildings[building_index] = item
    city.culture[city.owner] = city.culture.get(city.owner, 0) + rate
    expanded = before != expansion_level(city)
    return city, expanded


def advance_city_culture(game: GameState, city: City) -> bool:
    city, expanded = advance_city_culture_state(game, city)
    if expanded:
        refresh_ownership(game)
    return expanded
