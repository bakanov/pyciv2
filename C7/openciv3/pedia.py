"""Typed PediaIcons mappings used by scenarios and their media catalogs."""
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar


_Value = TypeVar("_Value")


def _add_fallback(primary: dict[str, _Value], fallback: dict[str, _Value]) -> None:
    for key, value in fallback.items():
        primary.setdefault(key, value)


@dataclass(frozen=True)
class UnitArt:
    default: str | None
    variations: dict[str, str]


@dataclass
class PediaIcons:
    unit_animations: dict[str, str] = field(default_factory=dict)
    technology_icons: dict[str, str] = field(default_factory=dict)
    leader_portraits: dict[str, str] = field(default_factory=dict)
    building_rows: dict[str, int] = field(default_factory=dict)
    large_icons: dict[str, str] = field(default_factory=dict)
    small_icons: dict[str, str] = field(default_factory=dict)
    unit_icons: dict[str, int] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path, encoding: str = "cp1252") -> "PediaIcons":
        return cls.parse(path.read_text(encoding=encoding, errors="replace"))

    @classmethod
    def load_layers(cls, paths: Sequence[Path], encoding: str = "cp1252") -> "PediaIcons":
        """Read paths in priority order, with the first catalog winning each key."""
        result = cls()
        for path in paths:
            layer = cls.load(path, encoding)
            _add_fallback(result.unit_animations, layer.unit_animations)
            _add_fallback(result.technology_icons, layer.technology_icons)
            _add_fallback(result.leader_portraits, layer.leader_portraits)
            _add_fallback(result.building_rows, layer.building_rows)
            _add_fallback(result.large_icons, layer.large_icons)
            _add_fallback(result.small_icons, layer.small_icons)
            _add_fallback(result.unit_icons, layer.unit_icons)
        return result

    @classmethod
    def parse(cls, source: str) -> "PediaIcons":
        result = cls()
        lines = source.splitlines()
        for index, key in enumerate(lines[:-1]):
            following = lines[index + 1].strip()
            second = lines[index + 2].strip() if index + 2 < len(lines) else ""
            if key.startswith("#ANIMNAME_"):
                result.unit_animations.setdefault(key[10:], following)
            elif key.startswith("#TECH") and not key.endswith("_LARGE"):
                result.technology_icons[key[1:]] = following
            elif key.startswith("#RACE") and second:
                result.leader_portraits[key[1:].upper()] = second
            elif key.startswith("#ICON_BLDG"):
                try:
                    result.building_rows[key[6:]] = int(second)
                except ValueError:
                    pass  # Older catalogs use BIQ order instead of an explicit row.
            elif key.startswith("#UNITICON_PRTO"):
                try:
                    result.unit_icons[key[10:]] = int(following)
                except ValueError:
                    pass
            elif key.startswith("#ICON_PRTO") and second:
                result.large_icons[key[6:]] = following
                result.small_icons[key[6:]] = second
        return result

    def unit_art(self, civilopedia: str) -> UnitArt:
        prefix = civilopedia + "_"
        variants = {key[len(prefix):]: value for key, value in self.unit_animations.items() if key.startswith(prefix)}
        default = self.unit_animations.get(civilopedia)
        if default is None and variants:
            default = next(iter(variants.values()))
        return UnitArt(default, variants)

    def building_row(self, civilopedia: str, rules_index: int) -> int:
        return self.building_rows.get(civilopedia, rules_index)

    def unit_icon(self, civilopedia: str, rules_index: int, *, era: str = "") -> int:
        return self.unit_icons.get(f"{civilopedia}_{era}", rules_index) if civilopedia and era else rules_index
