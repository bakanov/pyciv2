"""City ownership changes, destruction, capital relocation, and raids."""
from collections.abc import Sequence
from dataclasses import dataclass, replace

from .building_rules import BuildingEffect, is_regular_harbor, is_trade_harbor
from .cities import City, CityBuilding
from .citizen_moods import recalculate_all_moods_state
from .city_culture import refresh_ownership_state
from .game_state import GameState
from .inflows import Inflow
from strategy.grid_geometry import distance
from .scenario_model import CITY_ELIMINATION
from .unit_lifecycle import (
    RemovalResult, eliminate_if_needed_state, remove_unit_state, remove_units_state,
)
from .units import Unit
from .victory import VictoryKind
from .world import Overlay


def capital_score(game: GameState, city: City, *, neighbor_distance: int | None = None) -> int:
    score = sum(3 if resident.nationality == city.owner else 1 for resident in city.residents)
    score += sum(unit.owner == city.owner and (unit.x, unit.y) == (city.x, city.y)
                 and (game.scenario.rules.units[unit.prototype].attack > 0 or game.scenario.rules.units[unit.prototype].defense > 0)
                 for unit in game.units)
    center = game.world.tile_at(city.x, city.y)
    assert center is not None
    rules = game.scenario.rules.global_rules[0]
    if neighbor_distance is None:
        neighbor_distance = rules.capital_neighbor_distance
    for neighbor in game.cities:
        if neighbor.id == city.id or neighbor.owner != city.owner:
            continue
        tile = game.world.tile_at(neighbor.x, neighbor.y)
        assert tile is not None
        if distance(game.world, center, tile) <= neighbor_distance:
            score += 1 + int(neighbor.size > rules.maximum_level1_city_size) + int(neighbor.size > rules.maximum_level2_city_size)
    return score


def relocate_capital(game: GameState, owner: int, *, neighbor_distance: int | None = None) -> City | None:
    _, city = relocate_capital_state(game, owner, neighbor_distance=neighbor_distance)
    return city


def relocate_capital_state(
    game: GameState, owner: int, *, neighbor_distance: int | None = None,
) -> tuple[GameState, City | None]:
    cities = [city for city in game.cities if city.owner == owner]
    if not cities or any(city.capital for city in cities):
        return game, None
    selected = max(cities, key=lambda city: capital_score(game, city, neighbor_distance=neighbor_distance))
    index = next(index for index, other in enumerate(game.cities) if other.id == selected.id)
    selected.capital = True
    palace = next((index for index, building in enumerate(game.scenario.rules.buildings)
                   if building.effects & BuildingEffect.CENTER_OF_EMPIRE), None)
    if palace is not None and not any(item.building == palace for item in selected.buildings):
        selected.buildings.append(CityBuilding(palace, owner, game.year))
    game.cities[index] = selected
    return game, selected


@dataclass(frozen=True)
class CityDestruction:
    city_id: int
    removed_units: tuple[int, ...]
    defeated: tuple[int, ...]
    new_capital: int | None
    city_owner: int
    city_name: str
    position: tuple[int, int]


@dataclass(frozen=True)
class CityCapture:
    city_id: int
    former_owner: int
    captor: int
    city_name: str
    position: tuple[int, int]


def transfer_city_state(game: GameState, city: City, new_owner: int, *, conquered: bool = False) -> GameState:
    """Keep the city's identity, population and culture while resetting its orders."""
    if city.is_village and not conquered:
        raise ValueError('Villages cannot change allegiance voluntarily')
    rules = game.scenario.rules.buildings
    buildings = [item for item in city.buildings if not (rules[item.building].effects & BuildingEffect.CENTER_OF_EMPIRE)
                 and (not conquered or rules[item.building].spaceship_part < 0)]
    trade = game.harbor_trade
    upgraded_harbor = next((item for item in buildings if is_trade_harbor(rules[item.building])), None)
    if upgraded_harbor is not None and (trade is None or new_owner not in trade.merchants):
        harbor = next(i for i, building in enumerate(rules) if is_regular_harbor(building))
        buildings.remove(upgraded_harbor)
        if all(item.building != harbor for item in buildings):
            buildings.append(replace(upgraded_harbor, building=harbor))
    index = next(index for index, other in enumerate(game.cities) if other.id == city.id)
    game.cities[index] = replace(city, owner=new_owner, capital=False, buildings=buildings, shields_stored=0,
                                 producing_unit=None, producing_building=None,
                                 producing_inflow=Inflow.WEALTH if city.is_village else None,
                                 residents=[replace(person, tile_worked=None) for person in city.residents])
    if conquered and city.capital and not _spaceship_launched(game, city.owner):
        game = _remove_space_progress(game, city.owner)
    game, _ = relocate_capital_state(game, city.owner)
    game, _ = relocate_capital_state(game, new_owner)
    game = refresh_ownership_state(game, allocate_unassigned=True)
    return recalculate_all_moods_state(game)


def capture_city_state(game: GameState, city: City, captor: int) -> tuple[GameState, CityCapture]:
    former_owner = city.owner
    point = city.x, city.y
    owner = game.players[former_owner]
    forced_elimination = False
    if not owner.barbarian and game.scenario.options.victory_flags & CITY_ELIMINATION:
        owner.cities_lost += 1
        game.players[former_owner] = owner
        forced_elimination = owner.cities_lost >= game.scenario.city_elimination_limit
    game = transfer_city_state(game, city, captor, conquered=True)
    if forced_elimination:
        game = raze_cities_state(game, [other for other in game.cities if other.owner == former_owner])
    else:
        game, _ = remove_units_state(game, [unit for unit in game.units if unit.owner == former_owner
                                            and (unit.x, unit.y) == point])
    game, _ = eliminate_if_needed_state(game, former_owner, force=forced_elimination)
    return game, CityCapture(city.id, former_owner, captor, city.name, point)


def _spaceship_launched(game: GameState, owner: int) -> bool:
    return game.winner is not None and game.winner.owner == owner and game.winner.kind is VictoryKind.SPACE_RACE


def _remove_space_progress(game: GameState, owner: int) -> GameState:
    buildings = game.scenario.rules.buildings
    for index in range(len(game.cities)):
        city = game.cities[index]
        if city.owner == owner:
            city.buildings = [item for item in city.buildings if buildings[item.building].spaceship_part < 0]
            game.cities[index] = city
    return game


def raze_cities(game: GameState, cities: Sequence[City]) -> None:
    raze_cities_state(game, cities)


def raze_cities_state(game: GameState, cities: Sequence[City]) -> GameState:
    if not cities:
        return game
    game.next_city_id = max(game.next_city_id, max(other.id for other in game.cities) + 1)
    coordinates = {(city.x, city.y) for city in cities}
    for city in cities:
        city.residents.clear()
    removed_ids = {city.id for city in cities}
    game.cities = [city for city in game.cities if city.id not in removed_ids]
    game.world = replace(game.world, tiles=tuple(
        replace(tile, overlay_terrain=tile.base_terrain, overlays=Overlay(0), ruin=1, installation_owner=None)
        if (tile.x, tile.y) in coordinates else tile for tile in game.world.tiles))
    game.scenario.world = game.world
    return refresh_ownership_state(game)


def destroy_city(game: GameState, city: City, *, conquered: bool = False) -> CityDestruction:
    _, result = destroy_city_state(game, city, conquered=conquered)
    return result


def destroy_city_state(game: GameState, city: City, *, conquered: bool = False) -> tuple[GameState, CityDestruction]:
    """Destroy the city and garrison, clearing space progress on enemy conquest of a capital."""
    if not any(other.id == city.id for other in game.cities):
        raise ValueError('City is not in this game')
    player = game.players[city.owner]
    eliminate = False
    if conquered and not player.barbarian and game.scenario.options.victory_flags & CITY_ELIMINATION:
        player.cities_lost += 1
        game.players[city.owner] = player
        eliminate = player.cities_lost >= game.scenario.city_elimination_limit
    lost = [other for other in game.cities if other.owner == city.owner] if eliminate else [city]
    coordinates = {(other.x, other.y) for other in lost}
    game = raze_cities_state(game, lost)
    game, garrison = remove_units_state(game, [unit for unit in game.units
                                               if unit.owner == city.owner and (unit.x, unit.y) in coordinates])
    game, result = eliminate_if_needed_state(game, city.owner, force=eliminate)
    game, capital = relocate_capital_state(game, city.owner)
    remaining = [other for other in game.cities if other.owner == city.owner]
    buildings = game.scenario.rules.buildings
    if conquered and city.capital and not _spaceship_launched(game, city.owner):
        game = _remove_space_progress(game, city.owner)
    else:
        launch_site = capital if capital is not None else next((other for other in remaining if other.capital), None)
        if launch_site is not None:
            index = next(index for index, other in enumerate(game.cities) if other.id == launch_site.id)
            destination = game.cities[index]
            destination.buildings.extend(item for item in city.buildings if buildings[item.building].spaceship_part >= 0)
            game.cities[index] = destination
    # Corruption and trade are computed from current state; no stale cache remains.
    return game, CityDestruction(city.id, garrison.removed + result.removed,
                           tuple(dict.fromkeys(garrison.defeated + result.defeated)),
                           None if capital is None else capital.id, city.owner, city.name, (city.x, city.y))


@dataclass(frozen=True)
class CityRaid:
    gold_taken: int
    removal: RemovalResult
    city_owner: int
    city_name: str
    position: tuple[int, int]


def ransack_city(game: GameState, barbarian: Unit, city: City) -> CityRaid:
    _, raid = ransack_city_state(game, barbarian, city)
    return raid


def ransack_city_state(game: GameState, barbarian: Unit, city: City) -> tuple[GameState, CityRaid]:
    """Apply the former Lua raid reward once a barbarian has entered the city."""
    if barbarian.owner != 0 or city.owner == 0 or (barbarian.x, barbarian.y) != (city.x, city.y):
        raise ValueError('Raid requires a barbarian inside a foreign city')
    if not any(other.id == city.id for other in game.cities) or not any(other.id == barbarian.id for other in game.units):
        raise ValueError('Raid participants are not in this game')
    player = game.players[city.owner]
    gold = max(0, player.gold // 4)
    game, removal = remove_unit_state(game, barbarian)
    player.gold -= gold
    game.players[city.owner] = player
    return game, CityRaid(gold, removal, city.owner, city.name, (city.x, city.y))
