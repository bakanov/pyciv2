"""Write Rome campaigns for the shared victory dialog and map overlay checks."""

from dataclasses import replace
from pathlib import Path
import sys

from civ3_console import native_api
from civ3_console.session import ConsoleSession
from openciv3.building_effects import SPACE_RACE_VICTORY, spaceship_requirements
from openciv3.cities import CityBuilding
from openciv3.city_production import create_city_unit
from openciv3.savegame import save
from openciv3.scenario_model import VICTORY_POINT_SCORING
from openciv3.visibility import update_visibility


def new_session() -> ConsoleSession:
    session, _ = native_api.advance(native_api.create_session("Rome", "Chieftain"))
    session, _ = native_api.execute(session, "select 0")
    session, _ = native_api.execute(session, "found Rome")
    session, _ = native_api.execute(session, "research Pottery")
    return session


def save_map_overlays(path: Path) -> None:
    session = new_session()
    game = session.game
    city = game.cities[0]
    rules = game.scenario.rules
    catapult_type = next(index for index, unit in enumerate(rules.units) if unit.name == "Catapult")
    warrior_type = next(index for index, unit in enumerate(rules.units) if unit.name == "Warrior")
    create_city_unit(game, city, catapult_type)
    target = create_city_unit(game, city, warrior_type)
    target.owner = target.nationality = 0
    target.x = target.previous_x = city.x + 2
    game.visibility = update_visibility(game.world, game.cities, game.units, rules, game.ownership, game.visibility)
    known = game.visibility[game.human_player].known
    markers = {(city.x - 2, city.y), (city.x - 6, city.y)}
    assert len(known & markers) == 1
    game.world = replace(game.world, tiles=tuple(
        replace(tile, victory_point=(tile.x, tile.y) in markers) for tile in game.world.tiles
    ))
    game.scenario.world = game.world
    game.scenario.options = replace(game.scenario.options, victory_flags=VICTORY_POINT_SCORING)
    save(session.controller, path)


def main(directory: Path) -> None:
    save_map_overlays(directory / "map-overlays.c7py")
    time_limit = new_session()
    game = time_limit.game
    game.scenario.options = replace(game.scenario.options, victory_flags=0, turn_limit=1)
    save(time_limit.controller, directory / "time-limit.c7py")
    time_limit, _, _, _, _ = native_api.turn_playback(time_limit, "end interactive")
    assert time_limit.game.winner is not None
    save(time_limit.controller, directory / "completed.c7py")

    space = new_session()
    game = space.game
    game.scenario.options = replace(game.scenario.options, victory_flags=SPACE_RACE_VICTORY)
    rules = game.scenario.rules
    parts = spaceship_requirements(rules)
    city = game.cities[0]
    for index, building in enumerate(rules.buildings):
        if building.spaceship_part in parts:
            city.buildings.extend(CityBuilding(index, city.owner, game.year)
                                  for _ in range(parts[building.spaceship_part]))
    save(space.controller, directory / "spaceship.c7py")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
