"""JSON media catalogs and Civ III's case-insensitive asset search order."""
import copy
from collections.abc import Iterator
import json
from dataclasses import dataclass
from pathlib import Path
from typing import TypeAlias, cast

from .civ3_paths import case_insensitive_file as case_insensitive_file
from .pcx import Crop
from .settings import Settings
from .atlas import crop_region

Json: TypeAlias = str | int | float | bool | None | list["Json"] | dict[str, "Json"]


def merge_patch(target: Json, patch: Json) -> Json:
    if not isinstance(patch, dict):
        return copy.deepcopy(patch)
    result: dict[str, Json] = copy.deepcopy(target) if isinstance(target, dict) else {}
    for key, value in patch.items():
        if value is None:
            result.pop(key, None)
        else:
            result[key] = merge_patch(result.get(key), value)
    return result


def read_object(path: Path) -> dict[str, Json]:
    value = cast(Json, json.loads(path.read_text(encoding="utf-8-sig")))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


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
            crop = cast(Crop, tuple(region))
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
        self.textures: dict[str, Json] = {}
        self.audio: dict[str, str] = {}
        self.reload()

    def reload(self) -> None:
        textures: Json = read_object(self.project / "GameModes/civ3/textures.json")
        audio = read_object(self.project / "GameModes/civ3/audio.json")
        if self.settings.standalone:
            textures = merge_patch(textures, read_object(self.project / "GameModes/standalone/textures.json"))
            audio.update(read_object(self.project / "GameModes/standalone/audio.json"))
        if not isinstance(textures, dict):
            raise ValueError("Texture catalog must be an object")
        if not all(isinstance(value, str) for value in audio.values()):
            raise ValueError("Audio catalog paths must be strings")
        self.textures = textures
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
        """Resolve a dynamic atlas descriptor after standalone catalog merging."""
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

    def technology_thumbnail(self, key: str, classic_path: str) -> TextureSpec | None:
        entry = self._texture_entry('tech_icons.small')
        if not isinstance(entry, dict) or entry.get('layout') != 'technology_replacement':
            return TextureSpec.parse(classic_path) if classic_path else None
        extra = entry.get('extra_data')
        if not isinstance(extra, dict):
            raise ValueError('Missing technology replacement catalog')
        directory, icons, fallback = extra.get('directory'), extra.get('icons'), extra.get('fallback')
        if not isinstance(directory, str) or not isinstance(icons, dict) or not isinstance(fallback, str):
            raise ValueError('Invalid technology replacement catalog')
        filename = icons.get(key, fallback)
        if not isinstance(filename, str):
            raise ValueError(f'Invalid technology replacement for {key}')
        descriptor = dict(entry)
        descriptor['path'] = directory.rstrip('/') + '/' + filename
        return TextureSpec.parse(descriptor)

    def _candidates(self, path: str) -> Iterator[Path]:
        root = self.settings.civ3_root
        prefixes = ("", "Conquests/Conquests", "Conquests/Scenarios", "civ3PTW/Scenarios")
        if root:
            for mod in self.mod_paths:
                for prefix in prefixes:
                    found = case_insensitive_file(root, f"{prefix}/{mod}/{path}")
                    if found:
                        yield found
        packaged = case_insensitive_file(self.project / "Assets", path)
        if self.settings.standalone:
            if packaged:
                yield packaged
            return
        if root:
            for prefix in ("Conquests", "civ3PTW", ""):
                found = case_insensitive_file(root, f"{prefix}/{path}")
                if found:
                    yield found
        if packaged:
            yield packaged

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
        root = root if root is not None else self.settings.civ3_root
        return root is not None and any(case_insensitive_file(root, prefix + "Art/buttonsFINAL.pcx")
                                       for prefix in ("Conquests/", "civ3PTW/", ""))

    def standalone_available(self) -> bool:
        return case_insensitive_file(self.project / 'Assets', 'Art/buttonsFINAL.png') is not None
