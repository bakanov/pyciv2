"""Create a Rome campaign where the capital will riot at the end of the turn."""

from pathlib import Path
import sys

from civ3_console import native_api
from openciv3.cities import CityBuilding
from openciv3.savegame import save


def main(path: Path) -> None:
    session, _ = native_api.advance(native_api.create_session("Rome", "Chieftain"))
    session, _ = native_api.execute(session, "found Rome")
    session, _ = native_api.execute(session, "research Pottery")
    game = session.game
    city = game.cities[0]
    for name in ("Barracks", "The Pyramids"):
        building = next(index for index, kind in enumerate(game.scenario.rules.buildings) if kind.name == name)
        city.buildings.append(CityBuilding(building, city.owner, game.year - 1000))
    duration = session.game.scenario.rules.global_rules[0].turn_penalty_for_each_hurry_sacrifice
    city.pop_rush_unhappiness_turns = 5 * duration
    save(session.controller, path)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
