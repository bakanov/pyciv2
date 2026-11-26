"""Copy loose Python modules and data beside a standard Godot export."""
import argparse
import shutil
from pathlib import Path
from setup_py4godot import BOOTSTRAP_FILES, unsupported_entry


PROJECT = Path(__file__).resolve().parents[1] / "C7"
ASSET_EXCLUDES = (".git", ".gitmodules", "*.import")


def stage(destination: Path) -> None:
    addon = PROJECT / "addons/py4godot"
    if not any(addon.glob("cpython-*-linux64/python")):
        raise FileNotFoundError("Install the Linux runtime with scripts/setup_py4godot.py")

    def ignore_binding_files(directory: str, names: list[str]) -> set[str]:
        ignored = set(shutil.ignore_patterns("__pycache__", "*.pyc")(directory, names))
        if Path(directory) == addon:
            ignored.update(BOOTSTRAP_FILES.intersection(names))
        ignored.update(name for name in names if unsupported_entry(name))
        return ignored

    def ignore_asset_files(directory: str, names: list[str]) -> set[str]:
        ignored = set(shutil.ignore_patterns(*ASSET_EXCLUDES)(directory, names))
        ignored.update(name for name in names if unsupported_entry(name))
        return ignored

    for source in PROJECT.glob("*.py"):
        shutil.copy2(source, destination / source.name)
    for directory in ("Audio", "Map", "Textures", "UIElements", "openciv3", "strategy", "civ", "civ3_ai", "civ3_console"):
        for source in (PROJECT / directory).rglob("*.py"):
            target = destination / source.relative_to(PROJECT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    for directory in ("Assets", "Text"):
        shutil.copytree(PROJECT / directory, destination / directory, dirs_exist_ok=True,
                        ignore=ignore_asset_files)
    for source in (PROJECT / "GameModes").rglob("*.json"):
        target = destination / source.relative_to(PROJECT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    for name in ("LICENSE", "NOTICE.md"):
        shutil.copy2(PROJECT.parent / name, destination / name)
    shutil.copytree(addon, destination / "addons/py4godot",
                    dirs_exist_ok=True, ignore=ignore_binding_files)
    unexpected = next((path for path in destination.rglob("*") if unsupported_entry(path.name)), None)
    if unexpected is not None:
        raise ValueError(f"Unsupported file in the Linux export: {unexpected.relative_to(destination)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    stage(args.destination.resolve(strict=True))


if __name__ == "__main__":
    main()
