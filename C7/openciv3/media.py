"""JSON media catalogs and Civ III's case-insensitive asset search order."""
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from .civ3_paths import case_insensitive_file as case_insensitive_file
from .json_io import Json, read_object
from .pcx import Crop
from .settings import Settings
from .atlas import crop_region

_CLASSIC_LAYERS = ("Conquests", "civ3PTW", "")


def _classic_candidates(root: Path, path: str) -> Iterator[Path]:
    for prefix in _CLASSIC_LAYERS:
        found = case_insensitive_file(root, f"{prefix}/{path}")
        if found is not None:
            yield found


@dataclass(frozen=True)
class TextureSpec:
    path: str
    crop: Crop | None = None
    shadows: bool = True
    transparent: frozenset[int] = frozenset((254, 255))
    alpha_path: str = ""
    alpha_row_offset: int = 0
    pure_alpha: bool = False

    @classmethod
    def parse(cls, entry: Json) -> "TextureSpec":
        if isinstance(entry, str):
            return cls(entry)
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise ValueError("Expected a texture path or texture descriptor")
        crop: Crop | None = None
        region = entry.get("crop_region")
        if region is not None:
            if not isinstance(region, list) or len(region) != 4 or not all(isinstance(x, int) for x in region):
                raise ValueError("Expected four integer crop coordinates")
            crop = cast(Crop, (region[0], region[1], region[2], region[3]))
        transparent = entry.get("transparent_color_indexes", [254, 255])
        if not isinstance(transparent, list) or not all(isinstance(x, int) and 0 <= x <= 255 for x in transparent):
            raise ValueError("Invalid transparent palette indices")
        return cls(str(entry["path"]), crop, bool(entry.get("shadows", True)),
                   frozenset(cast(list[int], transparent)), str(entry.get("alpha", "")),
                   int(cast(int, entry.get("alpha_row_offset", 0))), bool(entry.get("pure_alpha", False)))


class MediaCatalog:
    def __init__(self, project: Path, settings: Settings) -> None:
        self.project = project
        self.settings = settings
        self.mod_paths: list[str] = []
        self.textures = read_object(project / "GameModes/civ3/textures.json")
        audio = read_object(project / "GameModes/civ3/audio.json")
        if not all(isinstance(value, str) for value in audio.values()):
            raise ValueError("Audio catalog paths must be strings")
        self.audio = cast(dict[str, str], audio)

    def texture(self, key: str) -> TextureSpec:
        return TextureSpec.parse(self._texture_entry(key))

    def _texture_entry(self, key: str) -> Json:
        entry: Json = self.textures
        for part in key.split("."):
            if not isinstance(entry, dict) or part not in entry:
                raise KeyError(f"Texture config not found: {key}")
            entry = entry[part]
        return entry

    def atlas_texture(self, key: str, index: int = 0, *, era: int = 0,
                      kind: str = '', path_key: str = 'path') -> TextureSpec:
        entry = self._texture_entry(key)
        if not isinstance(entry, dict) or not isinstance(entry.get('layout'), str):
            raise ValueError(f'Missing atlas layout: {key}')
        extra = entry.get('extra_data')
        if not isinstance(extra, dict) or not isinstance(extra.get(path_key), str):
            raise ValueError(f'Missing atlas path {path_key}: {key}')
        descriptor = dict(entry)
        descriptor['path'] = extra[path_key]
        descriptor['crop_region'] = list(crop_region(cast(str, entry['layout']), index, era, kind))
        return TextureSpec.parse(descriptor)

    def base_terrain_paths(self) -> tuple[str, ...]:
        entry = self._texture_entry('terrain.base')
        extra = entry.get('extra_data') if isinstance(entry, dict) else None
        paths = extra.get('triple_sheets') if isinstance(extra, dict) else None
        if not isinstance(paths, list) or not paths or not all(isinstance(path, str) for path in paths):
            raise ValueError('Missing base terrain sheets in the media catalog')
        return tuple(cast(list[str], paths))

    def _candidates(self, path: str) -> Iterator[Path]:
        root = self.settings.civ3_root
        if root is None:
            return
        prefixes = ("", "Conquests/Conquests", "Conquests/Scenarios", "civ3PTW/Scenarios")
        for mod in self.mod_paths:
            for prefix in prefixes:
                found = case_insensitive_file(root, f"{prefix}/{mod}/{path}")
                if found:
                    yield found
        yield from _classic_candidates(root, path)

    def resolve(self, path: str) -> Path:
        found = next(self._candidates(path), None)
        if found is None:
            raise FileNotFoundError(path)
        return found

    def resolve_all(self, path: str, *, required: bool = True) -> tuple[Path, ...]:
        """Available catalog layers, highest priority first, without duplicates."""
        found = tuple(dict.fromkeys(self._candidates(path)))
        if required and not found:
            raise FileNotFoundError(path)
        return found

    def classic_available(self, root: Path | None = None) -> bool:
        return not self.missing_classic_files(root)

    def missing_classic_files(self, root: Path | None = None) -> tuple[str, ...]:
        """Report missing shared files needed to open the menu and start a map."""
        root = root if root is not None else self.settings.civ3_root
        rules = 'Conquests/conquests.biq'
        media = (self.texture('ui.button.inactive').path, 'Text/PediaIcons.txt',
                 self.texture('terrain.fog_of_war').path, *self.base_terrain_paths())
        if root is None:
            return (rules, *media)
        missing_rules = (rules,) if case_insensitive_file(root, rules) is None else ()
        return (*missing_rules, *(path for path in media if next(_classic_candidates(root, path), None) is None))
