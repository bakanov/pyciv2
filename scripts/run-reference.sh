#!/usr/bin/env bash
set -euo pipefail

project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
export OPENCIV3_REFERENCE_ROOT="$project_root/C7"
if [[ -x "$project_root/.venv/bin/python" ]]; then
    reference_python="$project_root/.venv/bin/python"
else
    reference_python="python3"
fi
export OPENCIV3_REFERENCE_PYTHON="${OPENCIV3_REFERENCE_PYTHON:-$reference_python}"
export PYTHONDONTWRITEBYTECODE=1

exec "$project_root/scripts/run-native.sh" "$@"
