#!/usr/bin/env python3
"""Compare map, minimap, city, and HUD inputs in both staged game modes."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


def capture(root: Path, mode: str, scratch: Path, save: Path | None, city: int,
            work_plot: bool, turns: int, output_dir: Path | None) -> dict:
    run = scratch / mode
    run.mkdir()
    artifacts = run if output_dir is None else output_dir / mode
    if artifacts != run:
        artifacts.mkdir()
    output = artifacts / "inputs.json"
    env = {
        **os.environ,
        "XDG_DATA_HOME": str(run / "data"),
        "XDG_CONFIG_HOME": str(run / "config"),
        "XDG_CACHE_HOME": str(run / "cache"),
        "OPENCIV3_TEST_RENDER_OUTPUT": str(output),
        "OPENCIV3_TEST_RENDER_CITY": str(city),
        "OPENCIV3_TEST_RENDER_SAVE": str(save) if save else "",
        "OPENCIV3_TEST_RENDER_WORK_PLOT": "1" if work_plot else "",
        "OPENCIV3_TEST_RENDER_TURNS": str(turns),
    }
    env.pop("OPENCIV3_REFERENCE_ROOT", None)
    script = root / "C7/Tests/capture_renderer_inputs.gd"
    log = artifacts / "godot.log"
    with log.open("w", encoding="utf-8") as stream:
        result = subprocess.run(
            [root / "scripts" / f"run-{mode}.sh", "--headless", "--resolution", "1152x768",
             "--fixed-fps", "10", "--script", script],
            cwd=root, env=env, stdout=stream, stderr=subprocess.STDOUT, timeout=90,
        )
    transcript = log.read_text(encoding="utf-8", errors="replace")
    if result.returncode or any(line.startswith(("SCRIPT ERROR:", "ERROR:"))
                                for line in transcript.splitlines()) or not output.is_file():
        raise ValueError(f"{mode} capture failed\n{transcript}")
    return json.loads(output.read_text(encoding="utf-8"))


def first_difference(python: object, rust: object, path: str) -> str | None:
    if isinstance(python, dict) and isinstance(rust, dict):
        if python.keys() != rust.keys():
            return f"{path} keys differ: {sorted(python.keys() ^ rust.keys())}"
        for key in python:
            result = first_difference(python[key], rust[key], f"{path}.{key}")
            if result is not None:
                return result
    elif isinstance(python, list) and isinstance(rust, list):
        if len(python) != len(rust):
            return f"{path} length differs: Python {len(python)}, Rust {len(rust)}"
        for index, (left, right) in enumerate(zip(python, rust, strict=True)):
            result = first_difference(left, right, f"{path}[{index}]")
            if result is not None:
                return result
    elif python != rust or isinstance(python, bool) != isinstance(rust, bool):
        return f"{path}: Python {python!r}, Rust {rust!r}"
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", type=Path, help="Common .c7py campaign to load in both modes.")
    parser.add_argument("--city", type=int, default=0, help="City ID whose input should be compared.")
    parser.add_argument("--work-plot", action="store_true",
                        help="Also compare render inputs after removing a worker from the city's first worked plot.")
    parser.add_argument("--turns", type=int, default=2,
                        help="Advance both campaigns and compare each turn. Use 0 to skip advancing.")
    parser.add_argument("--output-dir", type=Path, help="Keep the JSON captures and Godot logs for both modes.")
    options = parser.parse_args()
    if options.turns < 0:
        parser.error("--turns must be nonnegative")
    root = Path(__file__).resolve().parents[1]
    save = options.save.resolve() if options.save else None
    output_dir = options.output_dir.resolve() if options.output_dir else None
    try:
        if output_dir is not None:
            output_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="openciv3-render-inputs-") as directory:
            scratch = Path(directory)
            python = capture(root, "reference", scratch, save, options.city, options.work_plot, options.turns, output_dir)
            rust = capture(root, "native", scratch, save, options.city, options.work_plot, options.turns, output_dir)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(error, flush=True)
        return 1
    if output_dir is not None:
        print(f"Renderer captures and Godot logs saved in {output_dir}")
    if python.keys() != rust.keys():
        print(f"Capture checkpoints differ: {sorted(python.keys() ^ rust.keys())}")
        return 1
    failed = False
    for checkpoint in python:
        differences = [
            first_difference(python[checkpoint][view], rust[checkpoint][view], f"{checkpoint}.{view}")
            for view in ("map", "minimap", "city", "hud")
        ]
        for difference in differences:
            if difference is not None:
                print(difference)
                failed = True
        if all(difference is None for difference in differences):
            print(f"{checkpoint} — map, minimap, city, and HUD inputs match")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
