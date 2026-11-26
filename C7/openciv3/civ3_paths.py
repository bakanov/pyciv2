"""Resolve case-insensitive Civ III installation paths on Linux."""
from pathlib import Path


def case_insensitive_path(root: Path, relative: str) -> Path | None:
    parts = relative.replace("\\", "/").split("/")
    current = root
    for part in parts:
        if part in ("", "."):
            continue
        if part == "..":
            current = current.parent
            continue
        exact = current / part
        if exact.exists():
            current = exact
            continue
        if not current.is_dir():
            return None
        match = next((p for p in current.iterdir() if p.name.casefold() == part.casefold()), None)
        if match is None:
            return None
        current = match
    return current if current.exists() else None


def case_insensitive_file(root: Path, relative: str) -> Path | None:
    path = case_insensitive_path(root, relative)
    return path if path is not None and path.is_file() else None
