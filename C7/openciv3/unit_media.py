"""Unit art selection, INI animation lookup, and indexed frame conversion."""
from dataclasses import dataclass
from pathlib import Path
from posixpath import normpath

from .amb import read_amb
from .flic import Flic
from .media import MediaCatalog
from .pcx import Pcx
from .pedia import PediaIcons, art_name
from .text_encoding import read_civ3_text
from .unit_rules import UnitPrototype

__all__ = ('DIRECTIONS', 'UnitMedia', 'art_name', 'frame_layers', 'unit_icon_index')

# FLC row order, clockwise from southwest in Civ III's screen coordinates.
DIRECTIONS = ('SW', 'S', 'SE', 'E', 'NE', 'N', 'NW', 'W')


def unit_icon_index(prototype: UnitPrototype, pedia: PediaIcons | None, *, era: str) -> int:
    for key, index in prototype.icon_variants:
        if key == era:
            return index
    if pedia is not None:
        return pedia.unit_icon(prototype.civilopedia_entry, prototype.icon, era=era)
    return prototype.icon


def _read_section(source: str, section: str) -> dict[str, str] | None:
    # Civ III INIs can contain timestamps before the first section and bare keys
    # in the sound section. Only interpret assignments inside this section.
    values: dict[str, str] | None = None
    for raw in source.splitlines():
        line = raw.strip()
        if line.startswith('[') and ']' in line:
            if values is not None:
                break
            if line[1:line.index(']')].casefold() == section:
                values = {}
        elif values is not None and line and not line.startswith((';', '#')):
            key, equals, filename = line.partition('=')
            if equals:
                values[key.strip().casefold()] = filename.strip()
    return values


@dataclass(frozen=True)
class UnitSound:
    path: str
    delay: float = 0.0
    speed_percent: tuple[int, int] = (0, 0)
    volume_percent: tuple[int, int] = (100, 100)


class UnitMedia:
    """Cache for one catalog configuration; recreate after changing media/mods."""
    def __init__(self, catalog: MediaCatalog, *, encoding: str | None = None) -> None:
        self.catalog = catalog
        self.encoding = encoding
        catalogs = catalog.resolve_all('Text/PediaIcons.txt')
        self.pedia = PediaIcons.load_layers(catalogs, encoding)
        self._definitions: dict[str, list[dict[str, str]]] = {}
        self._effects: dict[str, list[dict[str, str]]] = {}
        self._sound_cues: dict[tuple[str, str], tuple[UnitSound, ...]] = {}
        self._animation_paths: dict[tuple[str, str], Path] = {}
        self._animations: dict[Path, Flic] = {}
        self._trajectories: dict[str, tuple[Flic, str]] = {}
        try:
            self.white_palette: bytes | None = Pcx.decode(
                catalog.resolve('Art/Units/Palettes/ntp00.pcx').read_bytes()).palette
        except FileNotFoundError:
            self.white_palette = None

    def animation_path(self, name: str, action: str = 'DEFAULT') -> Path:
        key = (name, action.lower())
        if key not in self._animation_paths:
            self._animation_paths[key] = self._resolve_animation(name, key[1])
        return self._animation_paths[key]

    def _resolve_animation(self, name: str, action: str) -> Path:
        directory = f'Art/Units/{name}'
        self._read_definitions(name)
        missing: FileNotFoundError | None = None
        for definitions in self._definitions[name]:
            # Use this layer's default when an optional action is absent. If the
            # layer's clips are unavailable, try the next INI for this same unit.
            filenames = dict.fromkeys((definitions.get(action, ''), definitions.get('default', '')))
            for filename in filenames:
                if filename:
                    try:
                        return self.catalog.resolve(f'{directory}/{filename}')
                    except FileNotFoundError as error:
                        missing = error
        if missing is not None:
            raise missing
        raise ValueError(f'Missing default animation: {name}')

    def _read_definitions(self, name: str) -> None:
        if name in self._definitions:
            return
        paths = self.catalog.resolve_all(f'Art/Units/{name}/{name}.ini')
        sources = [read_civ3_text(path, self.encoding) for path in paths]
        layers = [data for source in sources if (data := _read_section(source, 'animations')) is not None]
        if not layers:
            raise ValueError(f'Missing Animations section: {paths[0]}')
        self._definitions[name] = layers
        self._effects[name] = [data for source in sources if (data := _read_section(source, 'sound effects')) is not None]

    def sound_cues(self, name: str, action: str) -> tuple[UnitSound, ...]:
        """Resolve an animation's WAV or its AMB sequence from the original unit media."""
        key = name, action.casefold()
        if key not in self._sound_cues:
            self._sound_cues[key] = self._resolve_sound_cues(*key)
        return self._sound_cues[key]

    def _resolve_sound_cues(self, name: str, action: str) -> tuple[UnitSound, ...]:
        self._read_definitions(name)
        directory = f'Art/Units/{name}'
        for layer in self._effects[name]:
            filename = layer.get(action, '').replace('\\', '/')
            extension = Path(filename).suffix.casefold()
            if extension not in ('.wav', '.amb'):
                continue
            path = normpath(f'{directory}/{filename}')
            try:
                source = self.catalog.resolve(path)
                if extension == '.wav':
                    return (UnitSound(path),)
                effects = read_amb(source)
            except (OSError, ValueError):
                continue
            cues: list[UnitSound] = []
            sound_directory = path.rsplit('/', 1)[0]
            for effect in effects:
                # Some unit INIs reuse another unit's AMB and its WAV samples.
                wav_name = effect.wav_name.replace('\\', '/')
                sample = normpath(f'{sound_directory}/{wav_name}')
                if Path(sample).suffix.casefold() != '.wav':
                    continue
                try:
                    self.catalog.resolve(sample)
                except FileNotFoundError:
                    continue
                speed = (effect.min_random_speed, effect.max_random_speed) if effect.speed_random else (0, 0)
                volume = (effect.min_random_volume, effect.max_random_volume) if effect.volume_random else (100, 100)
                cues.append(UnitSound(sample, effect.delay_start, speed, volume))
            if cues:
                return tuple(cues)
        return ()

    def animation(self, name: str, action: str = 'DEFAULT') -> Flic:
        path = self.animation_path(name, action)
        if path not in self._animations:
            self._animations[path] = Flic.decode(path.read_bytes())
        return self._animations[path]

    def trajectory(self, name: str) -> tuple[Flic, str]:
        if name not in self._trajectories:
            directory = 'Art/Animations/Trajectory'
            ini = self.catalog.resolve(f'{directory}/{name}.ini')
            source = read_civ3_text(ini, self.encoding)
            animations = _read_section(source, 'animations') or {}
            filename = animations.get('death') or animations.get('default')
            if not filename:
                raise ValueError(f'Missing trajectory animation in {ini}')
            path = self.catalog.resolve(f'{directory}/{filename}')
            sounds = _read_section(source, 'sound effects') or {}
            sound = sounds.get('death', '')
            self._trajectories[name] = (Flic.decode(path.read_bytes()),
                                       f'{directory}/{sound}' if sound.casefold().endswith('.wav') else '')
        return self._trajectories[name]


def frame_layers(flic: Flic, direction: str = 'SE', frame: int = 0, *,
                 white_palette: bytes | None = None) -> tuple[bytes, bytes]:
    """Return base and untinted clothing RGBA layers, matching legacy rendering."""
    if white_palette is not None and len(white_palette) != 768:
        raise ValueError('Expected a 256-color RGB shading palette')
    row = DIRECTIONS.index(direction)
    # Some missiles and installations have only one or two facings.
    if row >= len(flic.animations):
        row = 0
    if frame < 0 or not flic.animations or frame >= len(flic.animations[row]):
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
