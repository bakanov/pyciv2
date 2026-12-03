"""Save a settled campaign in which the human can change government."""
from pathlib import Path
import sys

from civ3_console import native_api
from openciv3.savegame import save


def main(path: Path) -> None:
    session, _ = native_api.advance(native_api.create_session("Rome", "Chieftain"))
    session, _ = native_api.execute(session, "found Rome")
    native_api.debug_unlock_government(session)
    save(session.controller, path)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
