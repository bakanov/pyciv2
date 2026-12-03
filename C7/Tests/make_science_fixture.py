"""Save a campaign with a free discovery and an unresearched prerequisite."""
from pathlib import Path
import sys

from make_trade_fixture import create_trade_session
from openciv3.savegame import save


def main(path: Path) -> None:
    session = create_trade_session()
    game = session.game
    player = game.players[game.human_player]
    bronze = next(index for index, tech in enumerate(game.scenario.rules.technologies) if tech.name == "Bronze Working")
    player.known_technologies.discard(bronze)
    player.free_technologies = 1
    save(session.controller, path)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
