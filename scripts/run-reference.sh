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
export OPENCIV3_HARBOR_TRADE="${OPENCIV3_HARBOR_TRADE:-1}"
if [[ "$OPENCIV3_HARBOR_TRADE" == 1 ]]; then
    export OPENCIV3_MERCHANT_COAST="${OPENCIV3_MERCHANT_COAST:-$project_root/scenarios/Merchant-Coast.c7py}"
    export OPENCIV3_GODOT_PROJECT="${OPENCIV3_GODOT_PROJECT:-$project_root/build/merchant-native}"
    "$OPENCIV3_REFERENCE_PYTHON" "$project_root/scripts/stage-merchant-renderer.py" \
        --renderer "${OPENCIV3_RENDERER_DIR:-$project_root/build/native}" --output "$OPENCIV3_GODOT_PROJECT"
fi

exec "$project_root/scripts/run-native.sh" "$@"
