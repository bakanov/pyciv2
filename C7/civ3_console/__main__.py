"""Command-line entry point for scenario and save-file play."""
import argparse
from pathlib import Path
from random import Random
import sys

from openciv3.game_state import GameState
from openciv3.savegame import load, save
from openciv3.scenario_model import ScenarioDefinition
from openciv3.turn_controller import TurnController

from .session import ConsoleSession
from .terminal import run_session


class PersistentConsoleSession(ConsoleSession):
    def save(self, path: Path) -> None:
        save(self.controller, path)


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="Play OpenCiv3 in a text terminal without Godot")
    source = result.add_mutually_exclusive_group(required=True)
    source.add_argument("--scenario", type=Path, help="Conquests .biq scenario")
    source.add_argument("--load", type=Path, help="Compressed .c7py save")
    result.add_argument("--rules", type=Path, help="Default Conquests rules .biq; defaults to --scenario")
    result.add_argument("--civilization", help="Human civilization; defaults to the first playable one")
    result.add_argument("--difficulty", help="Difficulty name; defaults to the first ruleset entry")
    result.add_argument("--seed", type=int, default=0, help="Scenario selection and gameplay random seed")
    result.add_argument("--auto", type=int, metavar="TURNS", help="Autoplay this many turns before other commands")
    result.add_argument("--script", type=Path, help="Read console commands from a text file")
    result.add_argument("--batch", action="store_true", help="Exit after --auto/--script instead of reading stdin")
    return result


def create_session(arguments: argparse.Namespace) -> ConsoleSession:
    if arguments.load is not None:
        return PersistentConsoleSession(load(arguments.load))
    rules = arguments.rules or arguments.scenario
    definition = ScenarioDefinition.load(arguments.scenario, rules, seed=arguments.seed)
    civilization = arguments.civilization or definition.playable[0].name
    difficulty = arguments.difficulty or definition.difficulties[0].name
    definition.select(civilization, difficulty)
    game = GameState.from_scenario(definition)
    return PersistentConsoleSession(TurnController(game, Random(game.seed)))


def main(argv: list[str] | None = None) -> int:
    arguments = parser().parse_args(argv)
    try:
        session = create_session(arguments)
        commands = [f"auto {arguments.auto}"] if arguments.auto is not None else []
        if arguments.script is not None:
            commands.extend(line.strip() for line in arguments.script.read_text().splitlines()
                            if line.strip() and not line.lstrip().startswith("#"))
        return 0 if run_session(session, sys.stdin, sys.stdout, initial=commands, interactive=not arguments.batch) else 1
    except (OSError, ValueError) as error:
        print(f"Could not start console game: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
