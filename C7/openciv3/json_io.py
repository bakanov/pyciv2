"""Shared JSON data types and object loading."""
import json
from pathlib import Path
from typing import Any, TypeAlias, cast

Json: TypeAlias = Any


def read_object(path: Path) -> dict[str, Json]:
    value = cast(Json, json.loads(path.read_text(encoding="utf-8-sig")))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value
