"""Save a Rome turn with a neutral defender beside a catapult and an archer."""

from pathlib import Path
from random import Random
import sys

from civ3_console import native_api
from openciv3.city_production import create_city_unit
from openciv3.diplomacy_actions import establish_contact
from openciv3.savegame import save
from openciv3.visibility import update_visibility


def main(path: Path) -> None:
    session, _ = native_api.advance(native_api.create_session("Rome", "Chieftain"))
    for command in ("select 0", "found Rome", "research Pottery"):
        session, _ = native_api.execute(session, command)
    game = session.game
    human = game.human_player
    city = next(city for city in game.cities if city.owner == human)
    rival = next(civ.index for civ in game.scenario.civilizations if civ.name == "China")
    units = {unit.name: index for index, unit in enumerate(game.scenario.rules.units)}
    create_city_unit(game, city, units["Catapult"])
    create_city_unit(game, city, units["Archer"])
    defender = create_city_unit(game, city, units["Warrior"])
    defender.owner = defender.nationality = rival
    defender.x = defender.previous_x = city.x + 2
    defender.y = defender.previous_y = city.y
    game.visibility = update_visibility(
        game.world, game.cities, game.units, game.scenario.rules, game.ownership, game.visibility,
    )
    establish_contact(game, human, rival)
    assert not game.diplomacy.at_war(human, rival)
    session.controller.rng = Random(0)
    save(session.controller, path)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
