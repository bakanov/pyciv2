"""Godot texture creation over the typed PCX decoder and JSON catalogs."""
import base64
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from py4godot.classes.core import Rect2i
from py4godot.classes.Image import Format, Image
from py4godot.classes.ImageTexture import ImageTexture
from py4godot.classes.Marshalls import Marshalls
from py4godot.classes.Texture2D import Texture2D

from .media import MediaCatalog, TextureSpec
from .pcx import Pcx
from .pedia import PediaIcons, default_race
from .runtime import services
from .unit_media import UnitMedia, frame_layers

_textures: dict[str, Texture2D] = {}
_descriptor_textures: dict[tuple[TextureSpec, Path, Path | None], Texture2D] = {}
_pcx: dict[Path, Pcx] = {}
_player_colors: dict[int, tuple[int, int, int]] = {}
_unit_media: UnitMedia | None = None
_unit_frames: dict[tuple[Path, str, int], "UnitFrame"] = {}


@dataclass(frozen=True)
class UnitFrame:
    base: Texture2D
    clothing: Texture2D
    width: int
    height: int
    left: float
    top: float


def image_from_pixels(width: int, height: int, pixel_format: int, pixels: bytes, *,
                      reuse: Image | None = None) -> Image:
    # Marshal contiguous data in one native call.
    data = Marshalls.instance().base64_to_raw(base64.b64encode(pixels).decode('ascii'))
    if reuse is not None:
        reuse.set_data(width, height, False, pixel_format, data)
        return reuse
    return Image.create_from_data(width, height, False, pixel_format, data)


def unit_media() -> UnitMedia:
    global _unit_media
    runtime = services()
    if _unit_media is None or _unit_media.encoding != runtime.text_encoding:
        _unit_frames.clear()
        _unit_media = UnitMedia(runtime.media, encoding=runtime.text_encoding)
    return _unit_media


def load_unit_frame(name: str, action: str = 'DEFAULT', direction: str = 'SE',
                    frame: int = 0) -> UnitFrame:
    media = unit_media()
    key = (media.animation_path(name, action), direction, frame)
    if key not in _unit_frames:
        flic = media.animation(name, action)
        base, clothing = frame_layers(flic, direction, frame, white_palette=media.white_palette)
        textures: list[Texture2D] = []
        for rgba in (base, clothing):
            image = image_from_pixels(flic.width, flic.height, Format.FORMAT_RGBA8, rgba)
            textures.append(ImageTexture.create_from_image(image))
        _unit_frames[key] = UnitFrame(textures[0], textures[1], flic.width, flic.height,
                                     flic.offset_left - (flic.original_width or flic.width) / 2,
                                     flic.offset_top - (flic.original_height or flic.height) / 2)
    return _unit_frames[key]


def clear_textures() -> None:
    global _unit_media
    _unit_frames.clear()
    _unit_media = None
    _textures.clear()
    _descriptor_textures.clear()
    _pcx.clear()
    _player_colors.clear()


def set_scenario_media(paths: Sequence[str]) -> None:
    """Keep native textures when a scene uses the same media search paths."""
    catalog = services().media
    search_paths = list(paths)
    if catalog.mod_paths != search_paths:
        catalog.mod_paths = search_paths
        clear_textures()


def read_pcx(path: Path) -> Pcx:
    if path not in _pcx:
        _pcx[path] = Pcx.decode(path.read_bytes())
    return _pcx[path]


def load_texture(key: str) -> Texture2D:
    if key in _textures:
        return _textures[key]
    catalog = services().media
    texture = load_descriptor(catalog.texture(key), catalog)
    _textures[key] = texture
    return texture


def load_optional_texture(key: str) -> Texture2D | None:
    try:
        return load_texture(key)
    except FileNotFoundError:
        return None


def _pcx_pixels(spec: TextureSpec, path: Path, alpha_path: Path | None) -> tuple[int, int, bytes]:
    alpha = read_pcx(alpha_path) if alpha_path is not None else None
    return read_pcx(path).rgba(spec.crop, shadows=spec.shadows, transparent=spec.transparent,
                              pure_alpha=spec.pure_alpha, alpha=alpha, alpha_row_offset=spec.alpha_row_offset)


def _load_image(spec: TextureSpec, path: Path, alpha_path: Path | None) -> Image:
    if path.suffix.casefold() == ".pcx":
        width, height, rgba = _pcx_pixels(spec, path, alpha_path)
        return image_from_pixels(width, height, Format.FORMAT_RGBA8, rgba)
    image = Image.load_from_file(str(path))
    if image is None:
        raise ValueError(f"Could not decode texture: {path}")
    if spec.crop is not None:
        image = image.get_region(Rect2i.new4(*spec.crop))
    return image


def _resolve_image(spec: TextureSpec, catalog: MediaCatalog) -> tuple[Path, Path | None]:
    path = catalog.resolve(spec.path)
    alpha_path = catalog.resolve(spec.alpha_path) if spec.alpha_path and path.suffix.casefold() == '.pcx' else None
    return path, alpha_path


def load_descriptor(spec: TextureSpec, catalog: MediaCatalog) -> Texture2D:
    path, alpha_path = _resolve_image(spec, catalog)
    key = (spec, path, alpha_path)
    texture = _descriptor_textures.get(key)
    if texture is None:
        texture = ImageTexture.create_from_image(_load_image(spec, path, alpha_path))
        _descriptor_textures[key] = texture
    return texture


def load_border_texture(direction: str, hilly: bool, color_index: int) -> Texture2D:
    """Recolor a cropped border template, honoring classic and standalone catalogs."""
    from .atlas import crop_region
    from .border_render import recolor_border
    key = f'_border.{direction}.{int(hilly)}.{color_index}'
    if key in _textures:
        return _textures[key]
    catalog = services().media
    entry = catalog.textures['borders']
    assert isinstance(entry, dict)
    extra = entry['extra_data']
    assert isinstance(extra, dict) and isinstance(extra['path'], str)
    spec_data = dict(entry)
    spec_data['path'] = extra['path']
    spec_data['crop_region'] = list(crop_region('border', int(hilly and not entry.get('flat', False)), kind=direction))
    spec = TextureSpec.parse(spec_data)
    path, alpha_path = _resolve_image(spec, catalog)
    if path.suffix.casefold() == '.pcx':
        width, height, raw = _pcx_pixels(spec, path, alpha_path)
    else:
        source = _load_image(spec, path, alpha_path)
        source.convert(Format.FORMAT_RGBA8)
        width, height = source.get_width(), source.get_height()
        raw = base64.b64decode(Marshalls.instance().raw_to_base64(source.get_data()))
    rgba = recolor_border(raw, load_player_rgb(color_index))
    result = ImageTexture.create_from_image(image_from_pixels(width, height, Format.FORMAT_RGBA8, rgba))
    _textures[key] = result
    return result


def load_city_texture(size_rank: int, era: int, walls: bool) -> Texture2D:
    from .atlas import crop_region
    key = f'_city.{size_rank}.{era}.{int(walls)}'
    if key in _textures:
        return _textures[key]
    catalog = services().media
    entry = catalog.textures['cities']
    assert isinstance(entry, dict)
    extra = entry['extra_data']
    assert isinstance(extra, dict)
    spec_data = dict(entry)
    spec_data['path'] = extra['wallsPath' if walls else 'path']
    spec_data['crop_region'] = list(crop_region('city', 0 if walls else size_rank, era))
    texture = load_descriptor(TextureSpec.parse(spec_data), catalog)
    _textures[key] = texture
    return texture


def load_leader_portrait(civilopedia: str, era: int, race_index: int = 0) -> Texture2D | None:
    race = civilopedia or 'RACE_' + default_race(race_index)
    relative = unit_media().pedia.leader_portraits.get(race)
    if relative is None:
        catalog = services().project / 'Assets/Text/LeaderPediaIcons.txt'
        relative = PediaIcons.load(catalog, services().text_encoding).leader_portraits.get(race)
    if relative is None:
        return None
    relative = relative.replace('\\', '/')
    filename = relative.rsplit('/', 1)[-1].replace('.pcx', '.png')
    image = Image.load_from_file('res://Assets/Art/leaderheads/' + filename)
    if image is None:
        return None
    region = image.get_region(Rect2i.new4(era * 115, 115, 115, 115))
    return ImageTexture.create_from_image(region)


def load_player_rgb(color_index: int) -> tuple[int, int, int]:
    if color_index in _player_colors:
        return _player_colors[color_index]
    catalog = services().media
    colors = catalog.textures['civ_colors']
    assert isinstance(colors, dict)
    color_entry = colors[f'color_{color_index}']
    assert isinstance(color_entry, dict)
    if isinstance(color_entry.get('hex_color'), str):
        code = str(color_entry['hex_color']).lstrip('#')
        color = (int(code[0:2], 16), int(code[2:4], 16), int(code[4:6], 16))
    else:
        spec = TextureSpec.parse(color_entry)
        path, alpha_path = _resolve_image(spec, catalog)
        if path.suffix.casefold() == '.pcx':
            _, _, rgba = _pcx_pixels(spec, path, alpha_path)
            color = (rgba[0], rgba[1], rgba[2])
        else:
            pixel = _load_image(spec, path, alpha_path).get_pixel(0, 0)
            color = (round(pixel.r * 255), round(pixel.g * 255), round(pixel.b * 255))
    _player_colors[color_index] = color
    return color
