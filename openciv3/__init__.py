"""Python implementation of OpenCiv3 game and scenario components."""

from pathlib import Path

# Share the same modules with Godot, which imports from the project root.
__path__.append(str(Path(__file__).resolve().parents[1] / "C7"  / "openciv3"))
