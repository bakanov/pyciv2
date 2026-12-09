#!/usr/bin/env python3
"""Export the staged OpenCiv3 Rust game for Linux x86-64."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from setup_godot import BINARY_NAME


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New directory for the Linux bundle.")
    parser.add_argument("--debug", action="store_true", help="Use the Godot debug export template.")
    options = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    project = (root / "build/native").resolve()
    if not (project / "export_presets.cfg").is_file():
        parser.error("Build the staged project with scripts/build-native.py first.")
    destination = options.destination.resolve()
    if destination.exists():
        parser.error(f"Destination already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    godot = os.environ.get("GODOT_BIN", str(root / ".tools/godot" / BINARY_NAME))
    export_option = "--export-debug" if options.debug else "--export-release"

    with tempfile.TemporaryDirectory(prefix=".openciv3-export-", dir=destination.parent) as scratch:
        work = Path(scratch)
        bundle = work / "bundle"
        bundle.mkdir()
        executable = bundle / "OpenCiv3.x86_64"
        subprocess.run(
            [godot, "--headless", "--path", str(project), export_option, "Native Linux", str(executable)],
            check=True,
        )
        for path in (executable, bundle / "OpenCiv3.pck", bundle / "libopenciv3_native.so"):
            if not path.is_file():
                raise FileNotFoundError(f"Godot export did not produce {path.name}")
        verification = work / "verify"
        verification.mkdir()
        subprocess.run(
            [godot, "--headless", "--path", str(verification), "--script", str(root / "scripts/check-linux-pack.gd"),
             "--", str(bundle / "OpenCiv3.pck")],
            check=True,
        )
        shutil.copytree(project / "GameModes/civ3", bundle / "GameModes/civ3")
        # The Quick Start rules use this mapping to select supported unit types.
        unit_art = Path("GameModes/standalone/unit-art.json")
        (bundle / unit_art).parent.mkdir()
        shutil.copy2(project / unit_art, bundle / unit_art)
        # Keep the optional reference engine outside the shared Godot pack.
        reference = bundle / "reference"
        reference.mkdir()
        source = root / "C7"
        ignore_cache = shutil.ignore_patterns("__pycache__", "*.pyc")
        for package in ("civ", "civ3_ai", "civ3_console", "openciv3", "strategy"):
            shutil.copytree(source / package, reference / package, ignore=ignore_cache)
        shutil.copytree(bundle / "GameModes", reference / "GameModes")
        (bundle / "scenarios").mkdir()
        shutil.copy2(root / "scenarios/Merchant-Coast.c7py", bundle / "scenarios/Merchant-Coast.c7py")
        for name in ("LICENSE", "NOTICE.md"):
            shutil.copy2(root / name, bundle / name)
        launcher = bundle / "OpenCiv3"
        launcher.write_text(
            '#!/bin/sh\nset -eu\ncd -- "$(dirname -- "$0")"\nexec ./OpenCiv3.x86_64 "$@"\n', encoding="utf-8"
        )
        launcher.chmod(0o755)
        bundle.rename(destination)
    print(f"Launch OpenCiv3 with {destination / 'OpenCiv3'}")


if __name__ == "__main__":
    main()
