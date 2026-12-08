"""Find a bundled or explicitly configured Rust forecast executable."""
from collections.abc import Iterator
import os
from pathlib import Path
import shutil


def forecast_workers(configured: str, binary: str) -> Iterator[str]:
    candidates = [configured]
    if configured == '1':
        root = Path(__file__).resolve().parents[2]
        name = binary + '.exe' if os.name == 'nt' else binary
        candidates = [str(root / 'build' / name),
                      str(root.parent / 'OpenCiv3-Diplomacy-Sim' / 'target' / 'release' / name), name]
    return (path for candidate in candidates if (path := shutil.which(candidate)) is not None)
