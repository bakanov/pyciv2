#!/usr/bin/env python3
"""Repository-local launcher for the Godot-free console frontend."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "C7"))

from civ3_console.__main__ import main

raise SystemExit(main())
