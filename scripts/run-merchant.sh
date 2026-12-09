#!/usr/bin/env bash
set -euo pipefail

trade_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
export OPENCIV3_HARBOR_TRADE=1
# Game-mode switches belong after Godot's `--` separator. Accept them on
# either side so "run-merchant.sh --standard-ai" also works from a terminal.
args=()
mode=
has_separator=false
for arg in "$@"; do
    case "$arg" in
        --standard-ai|--experimental-ai)
            if [[ -n "$mode" && "$mode" != "$arg" ]]; then
                echo "Choose one opponent mode." >&2
                exit 2
            fi
            mode="$arg"
            ;;
        --) has_separator=true; args+=("$arg") ;;
        *) args+=("$arg") ;;
    esac
done
if [[ "$has_separator" == false ]]; then
    args+=(--)
fi
args+=("${mode:---experimental-ai}")
exec "$trade_root/scripts/run-reference.sh" "${args[@]}"
