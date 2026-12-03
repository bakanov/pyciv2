"""Save a worker with a two-step trip and a scout with unexplored land ahead."""

from dataclasses import replace
from pathlib import Path
import sys

from civ3_console import native_api
from openciv3.savegame import save
from openciv3.visibility import update_visibility
from openciv3.world import Overlay


def save_fixture(path: Path, explore: bool) -> None:
    session, _ = native_api.advance(native_api.create_session("Rome", "Chieftain"))
    for command in ("found Rome", "research Pottery"):
        session, _ = native_api.execute(session, command)
    game = session.game
    unit = next(unit for unit in game.units if unit.owner == game.human_player)
    if explore:
        unit.prototype = next(index for index, kind in enumerate(game.scenario.rules.units) if kind.name == "Scout")
        unit.name = "Scout"
        unit.movement_remaining = 2
    else:
        unit.x = unit.previous_x = 50
        unit.y = unit.previous_y = 52
        unit.movement_remaining = 0.2
        developed = {(50, 52), (52, 52)}
        game.world = replace(game.world, tiles=tuple(
            replace(tile, overlays=Overlay.ROAD | Overlay.MINE)
            if (tile.x, tile.y) in developed else tile for tile in game.world.tiles))
        game.scenario.world = game.world
    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                        game.ownership, game.visibility)
    save(session.controller, path)


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    save_fixture(directory / "worker.c7py", explore=False)
    save_fixture(directory / "scout.c7py", explore=True)
