"""Interactive terminal I/O for the console command interpreter."""
from collections.abc import Iterable
from typing import TextIO

from .session import ConsoleSession, HELP


def run_session(session: ConsoleSession, source: TextIO, output: TextIO, *,
                initial: Iterable[str] = (), interactive: bool = True) -> None:
    output.write(session.advance_to_human() + "\n" + HELP + "\n")
    output.flush()

    def process(line: str) -> bool:
        try:
            result = session.execute(line)
        except (ValueError, OSError) as error:
            result = f"Error: {error}"
        output.write(result + "\n")
        output.flush()
        return result == "quit"

    for line in initial:
        output.write(f"civ3> {line}\n")
        if process(line):
            return
    if not interactive:
        return
    while True:
        output.write("civ3> ")
        output.flush()
        line = source.readline()
        if not line:
            return
        if process(line):
            return
