"""Create Rome campaigns with and without a specialist who can prevent a riot."""

from argparse import ArgumentParser
from dataclasses import replace
from pathlib import Path

from civ3_console import native_api
from openciv3.cities import CityBuilding
from openciv3.savegame import save


def main(path: Path, *, specialist_available: bool) -> None:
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
    if not specialist_available:
        rules = game.scenario.rules
        known = game.players[city.owner].known_technologies
        required = max(index for index in range(len(rules.technologies)) if index not in known)
        game.scenario.rules = replace(rules, citizens=tuple(
            kind if kind.default_citizen else replace(kind, prerequisite=required) for kind in rules.citizens))
    save(session.controller, path)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--specialist-available", action="store_true")
    args = parser.parse_args()
    main(args.destination, specialist_available=args.specialist_available)
