"""Save a human turn immediately before a visible barbarian attack."""

from pathlib import Path
from random import Random
import sys

from civ3_console import native_api
from openciv3.savegame import save
from openciv3.visibility import update_visibility


def main(path: Path) -> None:
    session, _ = native_api.advance(native_api.create_session("Rome", "Chieftain"))
    for command in ("select 0", "found Rome", "research Pottery", "end"):
        session, _ = native_api.execute(session, command)

    game = session.game
    game.barbarian_activity = 3
    attacker_id = int(native_api.debug_move_barbarian(session, 58, 54))
    attacker = next(unit for unit in game.units if unit.id == attacker_id)
    attacker.prototype = next(index for index, kind in enumerate(game.scenario.rules.units)
                              if kind.name == "Longbowman")
    attacker.name = "Longbowman"
    attacker.fortified = False
    attacker.hit_points = 2
    attacker.movement_remaining = 1.0

    defender = next(unit for unit in game.units if unit.owner == game.human_player)
    defender.prototype = next(index for index, kind in enumerate(game.scenario.rules.units)
                              if kind.name == "Warrior")
    defender.name = "Field Guard"
    defender.x = defender.previous_x = 56
    defender.y = defender.previous_y = 54
    defender.hit_points = 2
    defender.movement_remaining = 2.0

    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                        game.ownership, game.visibility)
    session.controller.rng = Random(4)
    save(session.controller, path)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
