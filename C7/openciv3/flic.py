"""Indexed Civ III FLC animations, including directional ring frames."""
from dataclasses import dataclass


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.position = 0

    def take(self, count: int) -> bytes:
        end = self.position + count
        if count < 0 or end > len(self.data):
            raise ValueError("Truncated FLC data")
        result = self.data[self.position:end]
        self.position = end
        return result

    def number(self, count: int, *, signed: bool = False) -> int:
        return int.from_bytes(self.take(count), "little", signed=signed)


def _pixels(kind: int, data: bytes, pixels: bytearray, width: int, height: int) -> None:
    reader = _Reader(data)

    def write(x: int, y: int, values: bytes) -> None:
        if not 0 <= y < height or x < 0 or x + len(values) > width:
            raise ValueError("FLC packet exceeds image bounds")
        start = y * width + x
        pixels[start:start + len(values)] = values

    if kind == 13:  # BLACK
        pixels[:] = bytes(width * height)
    elif kind == 16:  # COPY
        pixels[:] = reader.take(width * height)
    elif kind == 15:  # BYTE_RUN: obsolete packet count, then runs to row end
        for y in range(height):
            reader.take(1)
            x = 0
            while x < width:
                count = reader.number(1, signed=True)
                if count == 0:
                    raise ValueError("Zero-length FLC run")
                values = reader.take(-count) if count < 0 else reader.take(1) * count
                write(x, y, values)
                x += len(values)
    elif kind == 7:  # DELTA_FLC: word packets, row skips, optional odd last pixel
        lines = reader.number(2)
        y = 0
        for _ in range(lines):
            while True:
                opcode = reader.number(2)
                if opcode & 0xC000 == 0xC000:
                    y += 65536 - opcode
                elif opcode & 0xC000 == 0x8000:
                    write(width - 1, y, bytes((opcode & 255,)))
                elif opcode & 0xC000:
                    raise ValueError("Invalid FLC delta opcode")
                else:
                    break
            x = 0
            for _ in range(opcode):
                x += reader.number(1)
                count = reader.number(1, signed=True)
                values = reader.take(count * 2) if count >= 0 else reader.take(2) * -count
                write(x, y, values)
                x += len(values)
            y += 1
    else:
        raise ValueError(f"Unsupported FLC image chunk {kind}")


@dataclass(frozen=True)
class Flic:
    width: int
    height: int
    original_width: int
    original_height: int
    offset_left: int
    offset_top: int
    speed: int
    animation_time: int
    palette: bytes
    animations: tuple[tuple[bytes, ...], ...]

    @classmethod
    def decode(cls, data: bytes) -> "Flic":
        header = _Reader(data).take(128)

        def field(offset: int, size: int = 2) -> int:
            return int.from_bytes(header[offset:offset + size], "little")

        if field(4) != 0xAF12 or field(12) != 8:
            raise ValueError("Expected an 8-bit FLC file")
        width, height = field(8), field(10)
        directions, frames = field(96), field(98)
        has_rings = directions != 0
        if not has_rings:
            directions, frames = 1, field(6)
        if min(width, height, directions, frames) <= 0:
            raise ValueError("Invalid FLC dimensions or frame count")
        declared_size = field(0, 4)
        if declared_size < 128 or declared_size > len(data):
            raise ValueError("Invalid FLC file size")
        offset = field(80, 4) or 128
        if offset < 128 or offset >= declared_size:
            raise ValueError("Invalid FLC first frame offset")
        stream = _Reader(data[offset:declared_size])
        palette = bytearray(768)
        palette_loaded = False
        animations: list[tuple[bytes, ...]] = []
        for direction in range(directions):
            pixels = bytearray(width * height)
            images: list[bytes] = []
            for frame in range(frames + int(has_rings)):
                size = stream.number(4)
                if size < 16:
                    raise ValueError("Invalid FLC frame size")
                content = _Reader(stream.take(size - 4))
                if content.number(2) != 0xF1FA:
                    raise ValueError("Invalid FLC frame marker")
                chunks = content.number(2)
                content.take(8)
                # Ring frames transition back to frame zero; exclude from playback.
                if frame == frames:
                    continue
                kind = 0
                for chunk_index in range(chunks):
                    # Some unit exports reuse the first direction's palette but
                    # still count a palette chunk after each direction's first full frame.
                    if (direction > 0 and frame == 0 and chunks == 2 and chunk_index == 1
                            and kind == 15 and palette_loaded and content.position == len(content.data)):
                        break
                    size = content.number(4)
                    kind = content.number(2)
                    # Original Civ III exports leave the final palette size at
                    # the MSVC uninitialized-memory sentinel (0xCDCDCDCD).
                    if size == 0xCDCDCDCD and kind == 4 and chunk_index == chunks - 1:
                        size = len(content.data) - content.position + 6
                    chunk = content.take(size - 6)
                    if kind == 4:
                        colors = _Reader(chunk)
                        packets = colors.number(2)
                        index = 0
                        for _ in range(packets):
                            index += colors.number(1)
                            count = colors.number(1) or 256
                            if index + count > 256:
                                raise ValueError("FLC palette packet exceeds 256 colors")
                            palette[index * 3:(index + count) * 3] = colors.take(count * 3)
                            index += count
                        palette_loaded |= packets > 0
                    elif kind == 18:  # postage stamp preview, not frame pixels
                        continue
                    else:
                        _pixels(kind, chunk, pixels, width, height)
                images.append(bytes(pixels))
            animations.append(tuple(images))
        return cls(width, height, field(104), field(106), field(100), field(102),
                   field(16, 4), field(108), bytes(palette), tuple(animations))
