"""Unit art selection, INI animation lookup, and indexed frame conversion."""
from configparser import ConfigParser
from pathlib import Path

from .flic import Flic
from .media import MediaCatalog
from .pcx import Pcx
from .pedia import PediaIcons, UnitArt
from .unit_rules import UnitPrototype

# FLC row order, clockwise from southwest in Civ III's screen coordinates.
DIRECTIONS = ('SW', 'S', 'SE', 'E', 'NE', 'N', 'NW', 'W')


def unit_icon_index(prototype: UnitPrototype, pedia: PediaIcons | None, *, era: str) -> int:
    for key, index in prototype.icon_variants:
        if key == era:
            return index
    if pedia is not None:
        return pedia.unit_icon(prototype.civilopedia_entry, prototype.icon, era=era)
    return prototype.icon


def art_name(pedia: PediaIcons, civilopedia: str, *, era: str = '',
             captive_worker: bool = False, override: UnitArt | None = None) -> str:
    art = override if override is not None else pedia.unit_art(civilopedia)
    if captive_worker:
        slave = next((name for key, name in art.variations.items() if key.endswith('SLAVE')), None)
        if slave:
            return slave
    name = art.variations.get(era) or art.default
    if not name:
        raise ValueError(f'Missing unit art mapping: {civilopedia}')
    return name


class UnitMedia:
    """Cache for one catalog configuration; recreate after changing media/mods."""
    def __init__(self, catalog: MediaCatalog, *, encoding: str = 'cp1252') -> None:
        self.catalog = catalog
        self.encoding = encoding
        catalogs = catalog.resolve_all('Text/PediaIcons.txt', required=not catalog.settings.standalone)
        self.pedia = PediaIcons.load_layers(catalogs, encoding)
        self._definitions: dict[str, dict[str, str]] = {}
        self._animation_paths: dict[tuple[str, str], Path] = {}
        self._animations: dict[Path, Flic] = {}
        try:
            self.white_palette: bytes | None = Pcx.decode(
                catalog.resolve('Art/Units/Palettes/ntp00.pcx').read_bytes()).palette
        except FileNotFoundError:
            self.white_palette = None  # Standalone art may omit the shading palette.

    def animation_path(self, name: str, action: str = 'DEFAULT') -> Path:
        key = (name, action.lower())
        if key not in self._animation_paths:
            self._animation_paths[key] = self._resolve_animation(name, key[1])
        return self._animation_paths[key]

    def _resolve_animation(self, name: str, action: str) -> Path:
        if name not in self._definitions:
            path = self.catalog.resolve(f'Art/Units/{name}/{name}.ini')
            config = ConfigParser(interpolation=None, strict=False)
            config.read_string(path.read_text(encoding=self.encoding, errors='replace'))
            section = next((section for section in config.sections() if section.casefold() == 'animations'), None)
            if section is None:
                raise ValueError(f'Missing Animations section: {path}')
            self._definitions[name] = dict(config.items(section))
        definitions = self._definitions[name]
        default = definitions.get('default', '').strip()
        filename = definitions.get(action, '').strip()
        if filename and filename != default:
            try:
                return self.catalog.resolve(f'Art/Units/{name}/{filename}')
            except FileNotFoundError:
                # Custom unit INIs sometimes refer to optional clips they omit.
                if not default:
                    raise
        if not default:
            raise ValueError(f'Missing default animation: {name}')
        return self.catalog.resolve(f'Art/Units/{name}/{default}')

    def animation(self, name: str, action: str = 'DEFAULT') -> Flic:
        path = self.animation_path(name, action)
        if path not in self._animations:
            self._animations[path] = Flic.decode(path.read_bytes())
        return self._animations[path]


def frame_layers(flic: Flic, direction: str = 'SE', frame: int = 0, *,
                 white_palette: bytes | None = None) -> tuple[bytes, bytes]:
    """Return base and untinted clothing RGBA layers, matching legacy rendering."""
    if white_palette is not None and len(white_palette) != 768:
        raise ValueError('Expected a 256-color RGB shading palette')
    row = DIRECTIONS.index(direction)
    if frame < 0 or row >= len(flic.animations) or frame >= len(flic.animations[row]):
        raise ValueError('Unit animation frame out of range')
    base_colors: list[bytes] = []
    tint_colors: list[bytes] = []
    transparent = bytes(4)
    for index in range(256):
        rgb = flic.palette[index * 3:index * 3 + 3]
        tinted = index < 16 or (index < 64 and index % 2 == 0)
        if tinted:
            base, tint = transparent, (white_palette[index * 3:index * 3 + 3]
                                      if white_palette is not None else b'\xff\xff\xff') + b'\xff'
        elif 224 <= index <= 239:
            base, tint = b'\xff\xff\xff' + bytes(((index - 224) * 17,)), transparent
        elif index >= 240:
            base, tint = bytes((0, 0, 0, (255 - index) * 16)), transparent
        else:
            base, tint = rgb + b'\xff', transparent
        base_colors.append(base)
        tint_colors.append(tint)
    pixels = flic.animations[row][frame]
    return b''.join(base_colors[index] for index in pixels), b''.join(tint_colors[index] for index in pixels)
