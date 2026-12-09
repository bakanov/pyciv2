"""Prepare a coastal city and a worker for the native infrastructure test."""

from dataclasses import replace
from pathlib import Path
import sys

from openciv3.research import acquire_technology_result
from openciv3.savegame import load, save
from openciv3.visibility import update_visibility
from openciv3.world import LAND_ROUTES, Overlay


def main(output: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    controller = load(root / 'scenarios/Merchant-Coast.c7py')
    game = controller.game
    ostia = next(city for city in game.cities if city.name == 'Ostia')
    worker = next(unit for unit in game.units if unit.owner == ostia.owner and unit.name == 'Worker')
    worker.x, worker.y = 16, 12
    worker.previous_x, worker.previous_y = worker.x, worker.y
    paved = {(x, 12) for x in range(20, 32, 2)} | {(21, 11), (22, 10), (23, 9), (24, 8)}
    game.world = replace(game.world, tiles=tuple(
        replace(tile, overlays=(tile.overlays & ~LAND_ROUTES) | Overlay.COBBLESTONE_ROAD)
        if (tile.x, tile.y) in paved else tile for tile in game.world.tiles))
    game.scenario.world = game.world
    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules, game.ownership,
                                        game.visibility)
    map_knowledge = game.visibility[ostia.owner]
    game.visibility[ostia.owner] = map_knowledge.reveal(game.world, paved)
    rules = game.scenario.rules
    tech = next(i for i, t in enumerate(rules.technologies) if t.name == 'Monarchy')
    game, _, _ = acquire_technology_result(game, game.players[ostia.owner], tech)
    controller.game = game
    ostia.shields_stored = 99
    save(controller, output)
    print(worker.id)


if __name__ == '__main__':
    main(Path(sys.argv[1]))
