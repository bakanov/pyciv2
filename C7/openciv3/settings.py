"""INI preferences and portable save paths, independent of Godot and .NET."""
import configparser
import logging
import os
from pathlib import Path

from .civ3_paths import case_insensitive_file, case_insensitive_path


class CasePreservingConfig(configparser.ConfigParser):
    def optionxform(self, optionstr: str) -> str:
        return optionstr


class Settings:
    def __init__(self, path: Path) -> None:
        self.path = path.resolve()
        self.data = CasePreservingConfig(interpolation=None)
        if self.path.exists():
            self.data.read(self.path, encoding="utf-8-sig")

    def get(self, section: str, key: str, default: str = "") -> str:
        return self.data.get(section, key, fallback=default)

    def integer(self, section: str, key: str, default: int) -> int:
        try:
            return int(self.get(section, key, str(default)))
        except ValueError:
            return default

    def boolean(self, section: str, key: str, default: bool = False) -> bool:
        return self.get(section, key, str(default)).casefold() == "true"

    def set(self, section: str, key: str, value: str | int | bool) -> None:
        if not self.data.has_section(section):
            self.data.add_section(section)
        self.data.set(section, key, str(value).lower() if isinstance(value, bool) else str(value))

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("w", encoding="utf-8") as output:
                self.data.write(output)
        except OSError:
            logging.getLogger(__name__).exception("Could not save preferences to %s", self.path)

    @property
    def standalone(self) -> bool:
        return self.boolean("locations", "useStandaloneMode")

    def resolve(self, path: str) -> Path:
        return (self.path.parent / path).resolve()

    @property
    def civ3_root(self) -> Path | None:
        value = self.get("locations", "civ3InstallDir")
        if value:
            return self.resolve(value)
        environment = os.environ.get("CIV3_HOME")
        if environment:
            return Path(os.path.expandvars(environment)).expanduser().resolve()
        home = Path.home()
        data = Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
        steam_roots = (data / "Steam", home / ".steam/steam",
                       home / ".var/app/com.valvesoftware.Steam/data/Steam")
        for steam in steam_roots:
            candidate = steam / "steamapps/common/Sid Meier's Civilization III Complete"
            if case_insensitive_file(candidate, "Conquests/conquests.biq") is not None:
                return candidate.resolve()
        return None

    @property
    def scenario_directory(self) -> Path | None:
        root = self.civ3_root
        if root is None or not root.is_dir():
            return None
        for relative in ("Conquests/Scenarios", "Conquests/Conquests", "Conquests"):
            path = case_insensitive_path(root, relative)
            if path is not None and path.is_dir():
                return path
        return root

    @property
    def save_folder(self) -> Path:
        configured = self.get("locations", "SaveFolder")
        if configured:
            return self.resolve(configured)
        if not self.standalone and (civ3_root := self.civ3_root) is not None:
            return civ3_root / "Conquests/Saves"
        return self.path.parent / "Saves"

    @property
    def latest_save(self) -> str:
        # Windows paths also occur in settings transferred to Linux.
        return self.get("LastGame", "LatestSave").replace("\\", "/").split("/")[-1]

    @property
    def latest_save_directory(self) -> Path:
        latest = self.get("LastGame", "LatestSave")
        path = self.save_folder / latest
        return path.parent if latest and path.is_file() else self.save_folder

    @property
    def autosave_turns(self) -> int:
        return max(0, min(99, self.integer("Preferences", "AutosaveTurns", 5)))
