#!/usr/bin/env bash
set -euo pipefail
project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
godot_bin="${GODOT_BIN:-$project_root/.tools/godot/Godot_v4.7.2-stable_linux.x86_64}"
if [[ ! -x "$godot_bin" ]]; then
    echo "Set GODOT_BIN to a standard Godot 4.7.2 executable." >&2
    exit 1
fi
cd "$project_root/C7/native_standalone"
if [[ ! -d .godot/imported ]]; then
    "$godot_bin" --path . --headless --import
fi
args=("$@")
if [[ " $* " != *" --native "* ]]; then
    if [[ " $* " == *" -- "* ]]; then
        args+=(--native)
    elif [[ " $* " == *" --screenshot "* ]]; then
        args+=(-- --native --screenshot)
    else
        args+=(-- --native)
    fi
fi
exec "$godot_bin" --path . "${args[@]}"
