"""Create a turn-report fixture or a campaign ready for an AI declaration of war."""

from argparse import ArgumentParser
from dataclasses import replace
from pathlib import Path
from random import Random

from civ3_console import native_api
from openciv3.city_founding import can_found_city, found_city_state
from openciv3.city_production import create_city_unit
from openciv3.savegame import save
from openciv3.unit_rules import UnitOrder
from openciv3.units import Unit
from openciv3.visibility import update_visibility

from make_trade_fixture import create_trade_session


def main(path: Path) -> None:
    session = create_trade_session()
    for command in ("end", "research Pottery", "produce 0 Barracks", "economy 5 0"):
        session, _ = native_api.execute(session, command)
    game = session.game
    player = game.players[game.human_player]
    player.beakers = 100
    player.turns_researched = 10
    game.cities[0].shields_stored = 100
    warrior = next(index for index, unit in enumerate(game.scenario.rules.units) if unit.name == "Warrior")
    game.barbarian_activity = 3
    game.units.append(Unit(game.next_unit_id, warrior, 0, 0, "Warrior", 56, 52, 56, 52, 0, 2, 1.0))
    game.next_unit_id += 1
    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                        game.ownership, game.visibility, only_owner=0)
    session.controller.rng = Random(1)
    save(session.controller, path)


def save_strategy_fixture(path: Path) -> None:
    session, _ = native_api.execute(create_trade_session(), "end")
    game = session.game
    rome = game.human_player
    china = next(civ.index for civ in game.scenario.civilizations if civ.name == "China")
    capital = next(city for city in game.cities if city.owner == china)
    settler_type = next(index for index, kind in enumerate(game.scenario.rules.units)
                        if kind.orders & UnitOrder.BUILD_CITY)
    settler = create_city_unit(game, capital, settler_type)
    for tile in sorted(game.world.tiles, key=lambda tile: abs(tile.x - capital.x) + abs(tile.y - capital.y)):
        settler.x, settler.y = tile.x, tile.y
        if can_found_city(game, settler):
            break
    else:
        raise ValueError("No second city site for China")
    game, _ = found_city_state(game, settler, "Second China", rng=Random(1))
    session.controller.game = game
    for player in game.players:
        if player.civilization not in {0, rome, china}:
            player.included = False

    rival = game.players[china]
    rival.turns_until_priority_reevaluation = 0
    rival.gold = 200
    governments = list(game.scenario.rules.governments)
    governments[rival.government] = replace(
        governments[rival.government], free_units=0, free_units_per_town=0,
        free_units_per_city=0, free_units_per_metropolis=0, unit_cost=1,
    )
    game.scenario.rules = replace(game.scenario.rules, governments=tuple(governments))
    game.scenario.difficulties = tuple(
        replace(difficulty, additional_free_support=0, support_per_settlement=0)
        for difficulty in game.scenario.difficulties
    )
    game.barbarian_activity = 0
    game.visibility[china].known.clear()
    session.controller.rng = Random(4)
    save(session.controller, path)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--strategy", action="store_true")
    args = parser.parse_args()
    if args.strategy:
        save_strategy_fixture(args.path)
    else:
        main(args.path)
