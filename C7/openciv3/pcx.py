"""Typed decoder for the indexed, single-plane PCX images used by Civ III."""
from dataclasses import dataclass
from struct import unpack_from

Crop = tuple[int, int, int, int]


@dataclass(frozen=True)
class Pcx:
    width: int
    height: int
    indices: bytes
    palette: bytes

    @classmethod
    def decode(cls, data: bytes) -> "Pcx":
        if len(data) < 897 or data[0] != 10 or data[2:4] != b"\x01\x08" or data[65] != 1:
            raise ValueError("Expected an 8-bit, RLE, single-plane PCX")
        left, top, right, bottom = unpack_from("<4H", data, 4)
        width, height = right - left + 1, bottom - top + 1
        stride = int.from_bytes(data[66:68], "little")
        if width <= 0 or height <= 0 or stride < width:
            raise ValueError("Invalid PCX dimensions or scanline stride")
        if data[-769] != 12:
            raise ValueError("Missing 256-color PCX palette")
        size = stride * height
        decoded = bytearray()
        position, limit = 128, len(data) - 769
        while len(decoded) < size:
            if position >= limit:
                raise ValueError("Truncated PCX pixel data")
            value = data[position]
            position += 1
            count = 1
            if value & 0xC0 == 0xC0:
                count = value & 0x3F
                if count == 0 or position >= limit:
                    raise ValueError("Invalid PCX run")
                value = data[position]
                position += 1
            if len(decoded) + count > size:
                raise ValueError("PCX run exceeds image dimensions")
            decoded.extend(bytes((value,)) * count)
        indices = b"".join(decoded[y * stride:y * stride + width] for y in range(height))
        return cls(width, height, indices, data[-768:])

    def rgba(self, crop: Crop | None = None, *, shadows: bool = True,
             transparent: frozenset[int] | None = None,
             pure_alpha: bool = False, alpha: "Pcx | None" = None,
             alpha_row_offset: int = 0) -> tuple[int, int, bytes]:
        if transparent is None:
            transparent = frozenset((254, 255))
        x, y, width, height = crop or (0, 0, self.width, self.height)
        if min(x, y) < 0 or min(width, height) <= 0 or x + width > self.width or y + height > self.height:
            raise ValueError("Crop lies outside the PCX image")
        colors: list[bytes] = []
        for i in range(256):
            rgb = self.palette[3 * i:3 * i + 3]
            opacity = 0 if i in transparent else 255
            if pure_alpha:
                rgb, opacity = b"\0\0\0", 0 if i in transparent else 255 - rgb[0]
            elif shadows and i >= 240:
                rgb, opacity = b"\0\0\0", (255 - i) * 16
            colors.append(rgb + bytes((opacity,)))
        pixels = bytearray()
        if alpha is not None and (y - alpha_row_offset < 0 or y + height - alpha_row_offset > alpha.height or x + width > alpha.width):
            raise ValueError("Alpha crop lies outside the PCX image")
        for row in range(y, y + height):
            for col in range(x, x + width):
                index = self.indices[row * self.width + col]
                if alpha is None:
                    pixels.extend(colors[index])
                else:
                    alpha_index = alpha.indices[(row - alpha_row_offset) * alpha.width + col]
                    pixels.extend(self.palette[index * 3:index * 3 + 3])
                    pixels.append(alpha.palette[alpha_index * 3])
        return width, height, bytes(pixels)
