"""Minimal standalone console entry used by the Rust migration."""
from pathlib import Path
from random import Random

from openciv3.game_state import GameState
from openciv3.json_rules import decode_standalone_scenario
from openciv3.json_io import read_object
from openciv3.standalone import standalone_ruleset
from openciv3.turn_controller import TurnController


def main() -> int:
    rules_path = Path("GameModes/civ3/ruleset.json")
    definition, sizes = decode_standalone_scenario(standalone_ruleset(read_object(rules_path)), rules_path)
    definition.world_size = sizes[0]
    definition.selected_civilization = definition.playable[0].name
    definition.selected_difficulty = definition.difficulties[0].name
    game = GameState.from_scenario(definition)
    controller = TurnController(game, Random(game.seed))
    print("OpenCiv3 standalone Rust console")
    print("Civilizations: " + str(len(controller.game.players)))
    print("Cities: " + str(len(controller.game.cities)))
    print("Units: " + str(len(controller.game.units)))
    return 0


if __name__ == "__main__":
    main()
