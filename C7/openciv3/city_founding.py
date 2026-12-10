"""Settler founding and city-center terrain callbacks."""
from dataclasses import replace
from random import Random

from .building_rules import BuildingEffect
from .cities import CITY_FOUNDING_LIMIT, VILLAGE_STARTING_BORDER_LEVEL, City, CityBuilding, Resident
from .citizen_moods import recalculate_moods_state
from .city_culture import refresh_ownership_state
from .city_roads import connect_city_roads
from .corruption import corruption_levels
from .game_state import GameState
from .human_production import select_human_production, uses_human_production
from .inflows import Inflow
from civ3_ai.production_ai import choose_production, worker_production_types
from .rules import FoliageAction
from .unit_lifecycle import remove_unit_state
from .unit_rules import UnitOrder
from .units import Unit
from .world import LAND_ROUTES, Overlay


def can_found_city(game: GameState, settler: Unit) -> bool:
    if (settler.transported_by is not None or not any(unit.id == settler.id for unit in game.units)
            or game.players[settler.owner].defeated):
        return False
    if not game.scenario.rules.units[settler.prototype].orders & UnitOrder.BUILD_CITY:
        return False
    tile = game.world.tile_at(settler.x, settler.y)
    if tile is None or not game.scenario.rules.terrains[tile.overlay_terrain].allow_cities or tile.overlays & Overlay.BARBARIAN_CAMP:
        return False
    centers = {(city.x, city.y) for city in game.cities}
    return (tile.x, tile.y) not in centers and not any((neighbor.x, neighbor.y) in centers for neighbor in game.world.neighbors(tile))


def found_city(game: GameState, settler: Unit, name: str, *, rng: Random) -> City:
    game, city = found_city_state(game, settler, name, rng=rng)
    return city


def found_city_state(game: GameState, settler: Unit, name: str, *, rng: Random, recovery: bool = False) -> tuple[GameState, City]:
    if not can_found_city(game, settler):
        raise ValueError('Settler cannot found a city here')
    if not name.strip():
        raise ValueError('City name cannot be empty')
    rules = game.scenario.rules
    citizen = next((index for index, kind in enumerate(rules.citizens) if kind.default_citizen), None)
    if citizen is None:
        raise ValueError('City founding needs a default citizen type')
    tile = game.world.tile_at(settler.x, settler.y)
    assert tile is not None
    first = not any(city.owner == settler.owner for city in game.cities)
    is_village = game.will_found_village(settler.owner)
    border_level = VILLAGE_STARTING_BORDER_LEVEL if is_village and not game.legacy_village_borders else 1
    city = City(game.allocate_city_id(), settler.owner, name, tile.x, tile.y,
                first, False, 1, border_level, False, None, culture={settler.owner: 0},
                producing_inflow=Inflow.WEALTH if is_village else None, is_village=is_village)
    city.residents.append(Resident(citizen, settler.owner, city.id))
    if first:
        palace = next((index for index, building in enumerate(rules.buildings)
                       if building.effects & BuildingEffect.CENTER_OF_EMPIRE), None)
        if palace is not None:
            city.buildings.append(CityBuilding(palace, settler.owner, game.year))
    game.cities.append(city)
    if not is_village:
        previous = game.city_foundings.get(settler.owner, 0)
        game.city_foundings[settler.owner] = min(CITY_FOUNDING_LIMIT, previous + 1)
    # Preserve transport overlays for the tech-gated connection callback.
    foliage = rules.terrains[tile.overlay_terrain].worker_job in (
        FoliageAction.PLANT_FOREST, FoliageAction.CLEAR_FOREST, FoliageAction.CLEAR_WETLANDS,
    )
    cleared = replace(tile, overlay_terrain=tile.base_terrain if foliage else tile.overlay_terrain,
                      overlays=tile.overlays & LAND_ROUTES, ruin=0, installation_owner=None)
    game.world = replace(game.world, tiles=tuple(cleared if other == tile else other for other in game.world.tiles))
    game.world = connect_city_roads(game.world, (city,), game.players, rules)
    game.scenario.world = game.world
    game = refresh_ownership_state(game, allocate_unassigned=True)
    city = next(candidate for candidate in game.cities if candidate.id == city.id)
    corruption = corruption_levels(game)[city.id]
    city, _ = recalculate_moods_state(game, city, corruption)
    if uses_human_production(game, city.owner):
        city, _ = select_human_production(game, city)
    else:
        city = choose_production(game, city, corruption, rng=rng, worker_types=worker_production_types(game),
                                 founding_settler=settler.id, recovery=recovery).apply(city)
    city_index = next(index for index, candidate in enumerate(game.cities) if candidate.id == city.id)
    game.cities[city_index] = city
    game, removal = remove_unit_state(game, settler)
    return game, city
