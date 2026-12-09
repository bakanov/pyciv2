"""Save a worker with a two-step trip and a scout with unexplored land ahead."""

from dataclasses import replace
from pathlib import Path
import sys

from civ3_console import native_api
from openciv3.city_culture import refresh_ownership_state
from openciv3.savegame import save
from openciv3.visibility import update_visibility
from openciv3.worker_rules import improvement_for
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
        unit.y = unit.previous_y = 54
        unit.movement_remaining = 0.2
        rules = game.scenario.rules
        road = next(i for i, job in enumerate(rules.worker_jobs) if improvement_for(job) == Overlay.ROAD)
        game.scenario.rules = replace(rules, units=tuple(
            replace(kind, worker_jobs=frozenset({road})) if i == unit.prototype else kind
            for i, kind in enumerate(rules.units)))
        developed = {(50, 54), (52, 54)}
        # The worker travels along an existing road before reaching the only
        # missing tile between the two city centers.
        capital = game.cities[0]
        city_id = game.allocate_city_id()
        neighbor = replace(capital, id=city_id, name='Veii', x=54, y=56, capital=False, buildings=[],
                           residents=[replace(capital.residents[0], city=city_id, tile_worked=(54, 58))])
        game.cities.append(neighbor)
        corridor = developed | {(54, 54), (54, 56), (54, 58)}
        game.world = replace(game.world, tiles=tuple(
            replace(tile, base_terrain=1, overlay_terrain=1,
                    overlays=Overlay.ROAD | Overlay.MINE if (tile.x, tile.y) in developed else Overlay(0))
            if (tile.x, tile.y) in corridor else tile for tile in game.world.tiles))
        game.scenario.world = game.world
        session.controller.game = refresh_ownership_state(game, allocate_unassigned=True)
        game = session.game
    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                        game.ownership, game.visibility)
    save(session.controller, path)


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    save_fixture(directory / "worker.c7py", explore=False)
    save_fixture(directory / "scout.c7py", explore=True)
