#!/usr/bin/env bash
set -euo pipefail

project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ "${1:-}" == --legacy ]]; then
    printf '%s\n' 'Use scripts/run-reference.sh to play with the Python engine and shared Rust renderer.' >&2
    exit 2
fi
exec "$project_root/scripts/run-native.sh" "$@"
