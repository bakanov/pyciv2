"""City destruction, capital relocation, and barbarian raid outcomes."""
from collections.abc import Sequence
from dataclasses import dataclass, replace

from .building_rules import BuildingEffect
from .cities import City, CityBuilding
from .city_culture import refresh_ownership_state
from .game_state import GameState
from strategy.grid_geometry import distance
from .scenario_model import CITY_ELIMINATION
from .unit_lifecycle import (
    RemovalResult, eliminate_if_needed_state, regicide_survival_after_removal, remove_unit_state, remove_units_state,
)
from .unit_rules import UnitOrder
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


def abandonment_warning(game: GameState, city: City) -> str:
    garrison = {unit.id for unit in game.units if unit.owner == city.owner and (unit.x, unit.y) == (city.x, city.y)}
    message = f'Abandon {city.name} permanently?'
    if garrison:
        message += f'\nUnits in the city will be lost ({len(garrison)}).'
    survives = regicide_survival_after_removal(game, city.owner, garrison)
    if survives is None:
        survives = (any(other.owner == city.owner and other.id != city.id and other.size > 0
                        for other in game.cities)
                    or any(unit.owner == city.owner and unit.id not in garrison
                           and game.scenario.rules.units[unit.prototype].orders & UnitOrder.BUILD_CITY
                           for unit in game.units))
    if not survives:
        message += '\nThis will eliminate your civilization.'
    return message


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
    launched = (game.winner is not None and game.winner.owner == city.owner
                and game.winner.kind is VictoryKind.SPACE_RACE)
    if conquered and city.capital and not launched:
        for index in range(len(game.cities)):
            other = game.cities[index]
            if other.owner == city.owner:
                other.buildings = [item for item in other.buildings if buildings[item.building].spaceship_part < 0]
                game.cities[index] = other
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
