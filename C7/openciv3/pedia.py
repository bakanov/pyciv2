"""Typed PediaIcons mappings used by scenarios and their media catalogs."""
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .text_encoding import read_civ3_text


# Conquests ships these original portraits even when a localized base
# PediaIcons catalog omits the corresponding race records.
_CONQUESTS_LEADER_PORTRAITS = {
    'RACE_SUMERIA': 'Art/Advisors/x2_Gilgamesh advisor.pcx',
    'RACE_HATTI': 'Art/Advisors/x2_Mursilis advisor.pcx',
    'RACE_DUTCH': 'Art/Advisors/x2_William advisor.pcx',
    'RACE_PORTUGAL': 'Art/Advisors/x2_Henry advisor.pcx',
    'RACE_BYZANTINES': 'Art/Advisors/x2_Theodora advisor.pcx',
    'RACE_INCANS': 'Art/Advisors/x2_Pachacuti advisor.pcx',
    'RACE_MAYANS': 'Art/Advisors/x2_Smoke-Jaguar_advisor.pcx',
}


def _add_fallback_text(primary: dict[str, str], fallback: dict[str, str]) -> dict[str, str]:
    for key, value in fallback.items():
        primary.setdefault(key, value)
    return primary


def _add_fallback_int(primary: dict[str, int], fallback: dict[str, int]) -> dict[str, int]:
    for key, value in fallback.items():
        primary.setdefault(key, value)
    return primary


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
    def load(cls, path: Path, encoding: str | None = None) -> "PediaIcons":
        return cls.parse(read_civ3_text(path, encoding))

    @classmethod
    def load_layers(cls, paths: Sequence[Path], encoding: str | None = None) -> "PediaIcons":
        """Read paths in priority order, with the first catalog winning each key."""
        result = cls()
        for path in paths:
            layer = cls.load(path, encoding)
            result.unit_animations = _add_fallback_text(result.unit_animations, layer.unit_animations)
            result.technology_icons = _add_fallback_text(result.technology_icons, layer.technology_icons)
            result.leader_portraits = _add_fallback_text(result.leader_portraits, layer.leader_portraits)
            result.building_rows = _add_fallback_int(result.building_rows, layer.building_rows)
            result.large_icons = _add_fallback_text(result.large_icons, layer.large_icons)
            result.small_icons = _add_fallback_text(result.small_icons, layer.small_icons)
            result.unit_icons = _add_fallback_int(result.unit_icons, layer.unit_icons)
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

    def leader_portrait(self, civilopedia: str) -> str | None:
        key = civilopedia.upper()
        return self.leader_portraits.get(key) or _CONQUESTS_LEADER_PORTRAITS.get(key)

    def unit_icon(self, civilopedia: str, rules_index: int, *, era: str = "") -> int:
        return self.unit_icons.get(f"{civilopedia}_{era}", rules_index) if civilopedia and era else rules_index


DEFAULT_RACES = ("ROMANS", "EGYPTIANS", "GREEKS", "BABYLON", "GERMANS", "RUSSIAN", "CHINESE",
                 "AMERICAN", "JAPANESE", "FRENCH", "INDIAN", "PERSIAN", "AZTECS", "ZULU",
                 "IROQUOIS", "ENGLISH", "MONGOLS", "SPANISH", "VIKINGS", "OTTOMANS", "ARABS",
                 "CELTS", "CARTHAGINIANS", "KOREANS", "INCAS", "HUNGARY", "HUNGARY", "AMAZON",
                 "ISRAEL", "ETHIOPIA", "VIETNAM", "LATIN")


def default_race(index: int) -> str:
    return DEFAULT_RACES[index - 1] if 0 < index <= len(DEFAULT_RACES) else ""


def art_name(pedia: PediaIcons, civilopedia: str, *, era: str = '',
             captive_worker: bool = False, art_override: UnitArt | None = None) -> str:
    art = pedia.unit_art(civilopedia) if art_override is None else art_override
    if captive_worker:
        slave = next((name for key, name in art.variations.items() if key.endswith('SLAVE')), None)
        if slave:
            return slave
    name = art.variations.get(era) or art.default
    if not name:
        raise ValueError(f'Missing unit art mapping: {civilopedia}')
    return name
