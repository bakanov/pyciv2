"""Run the real console command interpreter on packaged rules."""
from pathlib import Path
from random import Random

from openciv3.game_state import GameState
from openciv3.json_io import read_object
from openciv3.json_rules import decode_standalone_scenario
from openciv3.standalone import standalone_ruleset
from openciv3.turn_controller import TurnController

from .session import ConsoleSession


COMMANDS: list[str] = ["select 0", "found Rome", "research Pottery", "economy 10 0", "cities", "status", "auto 10", "cities", "status"]


def main() -> int:
    rules_path = Path("GameModes/civ3/ruleset.json")
    definition, sizes = decode_standalone_scenario(standalone_ruleset(read_object(rules_path)), rules_path)
    definition.world_size = sizes[0]
    definition.selected_civilization = definition.playable[0].name
    definition.selected_difficulty = definition.difficulties[0].name
    game = GameState.from_scenario(definition)
    session = ConsoleSession(TurnController(game, Random(game.seed)))
    print(session.advance_to_human())
    for command in COMMANDS:
        print("civ3> " + command)
        print(session.execute(command))
    return 0


if __name__ == "__main__":
    main()
