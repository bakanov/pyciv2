"""INI preferences and portable save paths, independent of Godot and .NET."""
import configparser
import logging
import os
from pathlib import Path

from .civ3_paths import case_insensitive_file, case_insensitive_path


def _can_write_folder(folder: Path) -> bool:
    # A missing save directory can be created if its nearest ancestor is writable.
    parent = next((path for path in (folder, *folder.parents) if path.exists()), None)
    return parent is not None and parent.is_dir() and os.access(parent, os.W_OK | os.X_OK)


class CasePreservingConfig(configparser.ConfigParser):
    def optionxform(self, optionstr: str) -> str:
        return optionstr


class Settings:
    def __init__(self, path: Path, *, writable: Path | None = None, defaults: Path | None = None) -> None:
        self.path = path.resolve()
        self.writable = self.path.parent if writable is None else writable.resolve()
        self._defaults_path = defaults.resolve() if defaults is not None else None
        self._defaults = CasePreservingConfig(interpolation=None)
        if self._defaults_path is not None and self._defaults_path != self.path:
            self._defaults.read(self._defaults_path, encoding="utf-8-sig")
        self.data = CasePreservingConfig(interpolation=None)
        self.data.read(self.path, encoding="utf-8-sig")

    def get(self, section: str, key: str, default: str = "") -> str:
        return self.data.get(section, key, fallback=self._defaults.get(section, key, fallback=default))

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

    def _location(self, key: str) -> Path | None:
        value = self.get("locations", key)
        if not value:
            return None
        source = self.path
        if self._defaults_path is not None and not self.data.has_option("locations", key):
            source = self._defaults_path
        return (source.parent / value).resolve()

    @property
    def scenario_encoding(self) -> str | None:
        return self.get("locations", "scenarioEncoding").strip() or None

    @property
    def civ3_root(self) -> Path | None:
        if (configured := self._location("civ3InstallDir")) is not None:
            return configured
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
        if (configured := self._location("SaveFolder")) is not None:
            return configured
        if (classic := self._classic_save_folder()) is not None and _can_write_folder(classic):
            return classic
        return self.writable / "Saves"

    def _classic_save_folder(self) -> Path | None:
        root = self.civ3_root
        if root is None:
            return None
        conquests = case_insensitive_path(root, "Conquests") or root / "Conquests"
        return case_insensitive_path(conquests, "Saves") or conquests / "Saves"

    @property
    def latest_save(self) -> str:
        # Windows paths also occur in settings transferred to Linux.
        return self.get("LastGame", "LatestSave").replace("\\", "/").split("/")[-1]

    @property
    def latest_save_directory(self) -> Path:
        latest = self.get("LastGame", "LatestSave")
        folder = self.save_folder
        path = folder / latest
        return path.parent if latest and path.is_file() else folder

    @property
    def save_dialog_folder(self) -> Path:
        folder = self.latest_save_directory
        return folder if _can_write_folder(folder) else self.save_folder

    @property
    def load_folder(self) -> Path:
        folder = self.latest_save_directory
        if not folder.is_dir() and not self.get("locations", "SaveFolder"):
            if (classic := self._classic_save_folder()) is not None and classic.is_dir():
                return classic
        return folder

    @property
    def autosave_turns(self) -> int:
        return max(0, min(99, self.integer("Preferences", "AutosaveTurns", 5)))
