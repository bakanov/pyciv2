"""City destruction, capital relocation, and barbarian raid outcomes."""
from collections.abc import Sequence
from dataclasses import dataclass, replace

from .building_rules import BuildingEffect
from .cities import City, CityBuilding
from .city_culture import refresh_ownership
from .game_state import GameState
from strategy.grid import distance
from .scenario_model import CITY_ELIMINATION
from .unit_lifecycle import RemovalResult, eliminate_if_needed, remove_unit, remove_units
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
    cities = [city for city in game.cities if city.owner == owner]
    if not cities or any(city.capital for city in cities):
        return None
    selected = max(cities, key=lambda city: capital_score(game, city, neighbor_distance=neighbor_distance))
    selected.capital = True
    palace = next((index for index, building in enumerate(game.scenario.rules.buildings)
                   if building.effects & BuildingEffect.CENTER_OF_EMPIRE), None)
    if palace is not None and not any(item.building == palace for item in selected.buildings):
        selected.buildings.append(CityBuilding(palace, owner, game.year))
    return selected


@dataclass(frozen=True)
class CityDestruction:
    city_id: int
    removed_units: tuple[int, ...]
    defeated: tuple[int, ...]
    new_capital: int | None
    city_owner: int
    city_name: str
    position: tuple[int, int]


def raze_cities(game: GameState, cities: Sequence[City]) -> None:
    if not cities:
        return
    game.next_city_id = max(game.next_city_id, max(other.id for other in game.cities) + 1)
    coordinates = {(city.x, city.y) for city in cities}
    for city in cities:
        city.residents.clear()
    removed_ids = {city.id for city in cities}
    game.cities[:] = [city for city in game.cities if city.id not in removed_ids]
    game.world = replace(game.world, tiles=tuple(
        replace(tile, overlay_terrain=tile.base_terrain, overlays=Overlay(0), ruin=1, installation_owner=None)
        if (tile.x, tile.y) in coordinates else tile for tile in game.world.tiles))
    game.scenario.world = game.world
    refresh_ownership(game)


def destroy_city(game: GameState, city: City, *, conquered: bool = False) -> CityDestruction:
    """Destroy the city and garrison, clearing space progress on enemy conquest of a capital."""
    if not any(other.id == city.id for other in game.cities):
        raise ValueError('City is not in this game')
    player = game.players[city.owner]
    eliminate = False
    if conquered and not player.barbarian and game.scenario.options.victory_flags & CITY_ELIMINATION:
        player.cities_lost += 1
        eliminate = player.cities_lost >= game.scenario.city_elimination_limit
    lost = [other for other in game.cities if other.owner == city.owner] if eliminate else [city]
    coordinates = {(other.x, other.y) for other in lost}
    raze_cities(game, lost)
    garrison = remove_units(game, [unit for unit in game.units
                                  if unit.owner == city.owner and (unit.x, unit.y) in coordinates])
    result = eliminate_if_needed(game, city.owner, force=eliminate)
    capital = relocate_capital(game, city.owner)
    remaining = [other for other in game.cities if other.owner == city.owner]
    buildings = game.scenario.rules.buildings
    launched = (game.winner is not None and game.winner.owner == city.owner
                and game.winner.kind is VictoryKind.SPACE_RACE)
    if conquered and city.capital and not launched:
        for other in remaining:
            other.buildings[:] = [item for item in other.buildings if buildings[item.building].spaceship_part < 0]
    else:
        launch_site = capital if capital is not None else next((other for other in remaining if other.capital), None)
        if launch_site is not None:
            launch_site.buildings.extend(item for item in city.buildings if buildings[item.building].spaceship_part >= 0)
    # Corruption and trade are computed from current state; no stale cache remains.
    return CityDestruction(city.id, garrison.removed + result.removed,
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
    """Apply the former Lua raid reward once a barbarian has entered the city."""
    if barbarian.owner != 0 or city.owner == 0 or (barbarian.x, barbarian.y) != (city.x, city.y):
        raise ValueError('Raid requires a barbarian inside a foreign city')
    if not any(other.id == city.id for other in game.cities) or not any(other.id == barbarian.id for other in game.units):
        raise ValueError('Raid participants are not in this game')
    player = game.players[city.owner]
    gold = max(0, player.gold // 4)
    removal = remove_unit(game, barbarian)
    player.gold -= gold
    return CityRaid(gold, removal, city.owner, city.name, (city.x, city.y))
