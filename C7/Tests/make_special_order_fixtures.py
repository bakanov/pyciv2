"""Save campaigns with a unit ready to upgrade, pillage, join, or seize treasure."""
from dataclasses import replace
import os
from pathlib import Path
import sys

from civ3_console import native_api
from civ3_console.session import ConsoleSession
from openciv3.city_production import create_city_unit
from openciv3.civ3_paths import case_insensitive_file
from openciv3.hydrology import is_water
from openciv3.savegame import save
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitStrategy
from openciv3.unit_upgrade import upgrade_quote
from openciv3.visibility import update_visibility
from openciv3.world import Overlay


def discovery_session() -> ConsoleSession:
    installation = Path(os.environ["CIV3_HOME"])
    base = case_insensitive_file(installation, "Conquests/conquests.biq")
    scenario = case_insensitive_file(installation, "Conquests/Conquests/6 Age of Discovery.biq")
    if base is None or scenario is None:
        raise FileNotFoundError("Age of Discovery BIQ and Conquests rules are needed")
    definition = native_api.read_campaign_scenario(scenario, base, 67, None)
    session = native_api.create_scenario_session(definition, "Portugal", "Chieftain")
    session, _ = native_api.advance(session)
    return session


def save_core(path: Path) -> None:
    session = discovery_session()
    game = session.game
    port = next(city for city in game.cities if city.owner == game.human_player and city.name == "Azores")
    capital = next(city for city in game.cities if city.owner == game.human_player and city.capital)
    rules = game.scenario.rules
    caravel_type = next(index for index, kind in enumerate(rules.units) if kind.name == "Caravel")
    carrack_type = next(index for index, kind in enumerate(rules.units) if kind.name == "Carrack")
    worker_type = next(index for index, kind in enumerate(rules.units) if kind.name == "Worker")
    knight_type = next(index for index, kind in enumerate(rules.units) if kind.name == "Knight")
    player = game.players[port.owner]
    player.known_technologies.add(rules.units[carrack_type].prerequisite)
    center = game.world.tile_at(capital.x, capital.y)
    assert center is not None
    target = next(tile for tile in game.world.neighbors(center) if not is_water(tile) and tile.city < 0)
    game.world = replace(game.world, tiles=tuple(
        replace(tile, overlays=Overlay.MINE | Overlay.ROAD) if tile == target else tile
        for tile in game.world.tiles))
    game.scenario.world = game.world
    ship = create_city_unit(game, port, caravel_type)
    ship.hit_points -= 1
    joiner = create_city_unit(game, port, worker_type)
    joiner.name = "Test Joiner"
    pillager = create_city_unit(game, capital, knight_type)
    pillager.name = "Test Raider"
    pillager.x = pillager.previous_x = target.x
    pillager.y = pillager.previous_y = target.y
    game.visibility = update_visibility(game.world, game.cities, game.units, rules, game.ownership,
                                        game.visibility, only_owner=port.owner)
    quote = upgrade_quote(game, ship)
    if quote is None or quote.gold <= 0 or quote.prototype != carrack_type:
        raise ValueError(f"Expected a funded Caravel to Carrack fixture, got {quote}")
    player.gold = 300
    save(session.controller, path)
    player.gold = quote.gold - 1
    save(session.controller, path.with_stem("unfunded"))


def save_treasure(path: Path) -> None:
    session = discovery_session()
    game = session.game
    city = next(city for city in game.cities if city.owner == game.human_player and city.capital)
    rules = game.scenario.rules
    center = game.world.tile_at(city.x, city.y)
    assert center is not None
    target = next(tile for tile in game.world.neighbors(center) if not is_water(tile) and tile.city < 0)
    prize_type = next(index for index, unit in enumerate(rules.units) if unit.strategies & UnitStrategy.FLAG)
    escort_type = next(index for index, unit in enumerate(rules.units)
                       if unit.domain == UnitDomain.LAND and unit.attack > 0 and unit.movement > 0
                       and not unit.abilities & UnitAbility.IMMOBILE and city.owner in unit.available_to)
    city.name = "Treasure Capital"
    escort = create_city_unit(game, city, escort_type)
    escort.name = "Treasure Escort"
    prize = create_city_unit(game, city, prize_type)
    prize.name = "Test Treasure"
    for unit in (escort, prize):
        unit.x = unit.previous_x = target.x
        unit.y = unit.previous_y = target.y
    game.visibility = update_visibility(game.world, game.cities, game.units, rules, game.ownership,
                                        game.visibility, only_owner=city.owner)
    save(session.controller, path)


def save_fleet(path: Path) -> None:
    session = discovery_session()
    game = session.game
    capital = next(city for city in game.cities if city.owner == game.human_player and city.capital)
    port = game.world.tile_at(capital.x, capital.y)
    assert port is not None
    water = next(tile for tile in game.world.neighbors(port) if is_water(tile))
    rules = game.scenario.rules
    ship_type = next(index for index, kind in enumerate(rules.units) if kind.name == "Caravel")
    escort_type = next(index for index, kind in enumerate(rules.units) if kind.name == "Knight")
    prize_type = next(index for index, kind in enumerate(rules.units) if kind.strategies & UnitStrategy.FLAG)
    ship = create_city_unit(game, capital, ship_type)
    escort = create_city_unit(game, capital, escort_type)
    prize = create_city_unit(game, capital, prize_type)
    for unit, name in ((ship, "Test Caravel"), (escort, "Test Escort"), (prize, "Test Treasure")):
        unit.name = name
        unit.x = unit.previous_x = water.x
        unit.y = unit.previous_y = water.y
    escort.transported_by = ship.id
    prize.transported_by = escort.id
    save(session.controller, path)


if __name__ == "__main__":
    destination = Path(sys.argv[1])
    save_core(destination / "orders.c7py")
    save_treasure(destination / "treasure.c7py")
    save_fleet(destination / "fleet.c7py")
