"""Create a campaign with deterministic diplomacy for shared_trade_smoke.gd."""

from pathlib import Path
from random import Random
import sys

from civ3_console import native_api
from civ3_console.session import ConsoleSession
from openciv3.savegame import save


def create_trade_session() -> ConsoleSession:
    session, _ = native_api.advance(native_api.create_session("Rome", "Chieftain"))
    session, _ = native_api.execute(session, "found Rome")
    native_api.debug_establish_contact(session)
    game = session.game
    china = next(civ.index for civ in game.scenario.civilizations if civ.name == "China")
    bronze = next(index for index, tech in enumerate(game.scenario.rules.technologies)
                  if tech.name == "Bronze Working")
    game.players[game.human_player].known_technologies.add(bronze)
    game.players[china].known_technologies.discard(bronze)
    game.players[game.human_player].gold = 30
    game.players[china].gold = 40
    session.controller.rng = Random(1)
    return session


if __name__ == "__main__":
    save(create_trade_session().controller, Path(sys.argv[1]))
