"""Make worker-order, forest-clear, or mounted-settler replay fixtures."""
from argparse import ArgumentParser
from dataclasses import replace
import os
from pathlib import Path

from civ3_console import native_api
from openciv3.cities import City
from openciv3.civ3_paths import case_insensitive_file
from openciv3.city_culture import refresh_ownership_state
from openciv3.city_founding import can_found_city
from openciv3.city_production import create_city_unit
from openciv3.game_state import GameState
from openciv3.hydrology import is_water
from openciv3.savegame import save
from openciv3.unit_rules import UnitOrder
from openciv3.units import Unit
from openciv3.visibility import update_visibility
from openciv3.worker_rules import can_work, order_key, worker_job_cost, worker_speed
from openciv3.world import Overlay
from openciv3.world_vegetation import FOREST
from strategy.grid_geometry import distance


def prepare_forest(game: GameState, city: City, worker: Unit) -> None:
    rules = game.scenario.rules
    clear = next(index for index, job in enumerate(rules.worker_jobs) if order_key(job) == "ClearForest")
    origin = game.world.tile_at(city.x, city.y)
    assert origin is not None
    tile = next(tile for tile in game.world.neighbors(origin) if not is_water(tile))
    forest = replace(tile, overlay_terrain=FOREST)
    game.world = replace(game.world, tiles=tuple(forest if other == tile else other for other in game.world.tiles))
    game.scenario.world = game.world
    game.ownership[(tile.x, tile.y)] = city.id
    crew = create_city_unit(game, city, worker.prototype)
    crew.name = "Forest Crew"
    for member in (worker, crew):
        member.x = member.previous_x = tile.x
        member.y = member.previous_y = tile.y
    crew.worker_job = clear
    crew.worker_progress = worker_job_cost(game, forest, rules.worker_jobs[clear]) - (
        worker_speed(game, crew) + worker_speed(game, worker))
    crew.movement_remaining = 0.0
    assert crew.worker_progress >= 0 and can_work(game, worker, clear)


def main(path: Path, forest: bool) -> None:
    session, _ = native_api.advance(native_api.create_session("Rome", "Chieftain"))
    session, _ = native_api.execute(session, "found Rome")
    session, _ = native_api.execute(session, "research Pottery")
    if forest:
        session, _ = native_api.execute(session, "produce 0 Barracks")
    game = session.game
    city = next(city for city in game.cities if city.owner == game.human_player)
    worker = next(unit for unit in game.units if unit.owner == game.human_player and unit.name == "Worker")
    if forest:
        prepare_forest(game, city, worker)
    else:
        prepare_orders(game, city, worker)
    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules, game.ownership,
                                        game.visibility, only_owner=game.human_player)
    save(session.controller, path)


def save_mounted_settler(path: Path) -> None:
    installation = Path(os.environ["CIV3_HOME"])
    base = case_insensitive_file(installation, "Conquests/conquests.biq")
    if base is None:
        raise FileNotFoundError("The mounted-settler fixture needs the Conquests rules")
    definition = native_api.read_campaign_scenario(base, base, 67, None)
    prototype = next((index for index, kind in enumerate(definition.rules.units)
                      if kind.civilopedia_entry.casefold() == "mounted settler"), None)
    if prototype is None:
        raise ValueError("This fixture needs Conquests rules with the Mounted settler prototype")
    game = native_api.create_world_game(
        definition, definition.playable[0].name, definition.difficulties[0].name,
        0, 67, 1, 70, 4, 1, 1, 0, [rival.name for rival in definition.playable[1:4]],
        True, True,
    )
    session, _ = native_api.advance(native_api.session_from_world(game))
    game = session.game
    settler = next(unit for unit in game.units
                   if unit.owner == game.human_player and can_found_city(game, unit))
    settler.prototype = prototype
    settler.name = "Mounted Settler Fixture"
    save(session.controller, path)


def prepare_orders(game: GameState, city: City, worker: Unit) -> None:
    rules = game.scenario.rules
    origin = game.world.tile_at(city.x, city.y)
    assert origin is not None
    nearby = sorted(game.world.tiles, key=lambda tile: distance(game.world, origin, tile))
    irrigate = next(index for index, job in enumerate(rules.worker_jobs) if order_key(job) == "Irrigate")
    for tile in nearby:
        if tile == origin:
            continue
        test_tile = replace(tile, overlays=Overlay.MINE, freshwater=True)
        worker.x, worker.y = test_tile.x, test_tile.y
        if can_work(game, worker, irrigate, test_tile):
            game.world = replace(game.world, tiles=tuple(test_tile if other == tile else other for other in game.world.tiles))
            game.scenario.world = game.world
            break
    else:
        raise ValueError("No suitable irrigation site")
    worker.previous_x, worker.previous_y = worker.x, worker.y
    worker.movement_remaining = 1

    settler_type = next(index for index, kind in enumerate(rules.units) if kind.orders & UnitOrder.BUILD_CITY)
    settler = create_city_unit(game, city, settler_type)
    settler.name = "Founding Settler"
    city.culture[city.owner] = 10
    game = refresh_ownership_state(game)
    for tile in nearby:
        point = tile.x, tile.y
        if point != (worker.x, worker.y) and game.ownership.get(point) == city.id:
            settler.x, settler.y = tile.x, tile.y
            if can_found_city(game, settler):
                city.residents[0].tile_worked = point
                break
    else:
        raise ValueError("No nearby founding site")
    settler.previous_x, settler.previous_y = settler.x, settler.y

    warrior_type = next(index for index, kind in enumerate(rules.units) if kind.name == "Warrior")
    spare = create_city_unit(game, city, warrior_type)
    spare.name = "Spare Warrior"


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    fixture = parser.add_mutually_exclusive_group()
    fixture.add_argument("--forest", action="store_true")
    fixture.add_argument("--mounted-settler", action="store_true")
    args = parser.parse_args()
    if args.mounted_settler:
        save_mounted_settler(args.path)
    else:
        main(args.path, args.forest)
