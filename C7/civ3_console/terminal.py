"""Interactive terminal I/O for the console command interpreter."""
from collections.abc import Iterable
from typing import TextIO

from .session import ConsoleSession, HELP


def run_session(session: ConsoleSession, source: TextIO, output: TextIO, *,
                initial: Iterable[str] = (), interactive: bool = True) -> bool:
    """Run commands and report whether the session completed successfully."""
    output.write(session.advance_to_human() + "\n" + HELP + "\n")
    output.flush()

    def process(line: str) -> str | None:
        try:
            result = session.execute(line)
        except (ValueError, OSError) as error:
            output.write(f"Error: {error}\n")
            result = None
        else:
            output.write(result + "\n")
        output.flush()
        return result

    for line in initial:
        output.write(f"civ3> {line}\n")
        result = process(line)
        if result is None and not interactive:
            return False
        if result == "quit":
            return True
    while interactive:
        output.write("civ3> ")
        output.flush()
        line = source.readline()
        if not line or process(line) == "quit":
            break
    return True
