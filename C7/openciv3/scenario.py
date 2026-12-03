"""Conquests BIQ section reader. Record views reference the decompressed file."""
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .blast import decompress
from .text_encoding import civ3_encoding

if TYPE_CHECKING:
    from .world import WorldMap


def _integer(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 4 > len(data):
        raise ValueError(f"Truncated BIQ integer at byte {offset}")
    return int.from_bytes(data[offset:offset + 4], "little", signed=True)


def _text(data: bytes, encoding: str) -> str:
    return bytes(data).split(b"\0", 1)[0].decode(encoding, errors="replace")


def _named_fields(data: bytes, sections: dict[str, list[bytes]]) -> Iterator[bytes]:
    # Sample actual text fields, since binary attributes can contain long runs
    # of 0xff as sentinel values.
    yield data[32:672].split(b"\0", 1)[0]
    yield data[672:736].split(b"\0", 1)[0]
    for section, start, width in (
        ("TFRM", 4, 32), ("TECH", 4, 32), ("DIFF", 4, 64), ("PRTO", 8, 32), ("CITY", 6, 24),
    ):
        for row in sections.get(section, []):
            yield row[start:start + width].split(b"\0", 1)[0]
    for row in sections.get("RACE", []):
        if len(row) >= 32 and _integer(row, 4) > 0:
            yield row[8:32].split(b"\0", 1)[0]


@dataclass
class Scenario:
    title: str
    description: str
    sections: dict[str, list[bytes]]

    encoding: str = "cp1252"
    world: 'WorldMap | None' = None

    @classmethod
    def load(cls, path: str | Path, encoding: str | None = None) -> "Scenario":
        return cls.from_bytes(Path(path).read_bytes(), encoding)

    @classmethod
    def from_bytes(cls, raw: bytes, encoding: str | None = None, *, embedded: bool = False) -> "Scenario":
        if len(raw) >= 2 and raw[0] in (0, 1) and raw[1] in (4, 5, 6):
            raw = decompress(raw)
        if not embedded and len(raw) >= 736 and raw[:8] == b"BICXVER#" and _integer(raw, 24) == 11:
            raise ValueError("This Play the World scenario uses the older BIX format. Choose a Civilization III Conquests (.biq) scenario.")
        valid_signature = raw[:8] == b"BICXVER#" or (embedded and raw[:8] == b"BICQVER#")
        if len(raw) < 736 or not valid_signature or _integer(raw, 24) != 12:
            raise ValueError("Expected a Civilization III Conquests version 12 BIQ")
        data = raw
        sections: dict[str, list[bytes]] = {}
        offset = 736
        while offset < len(data):
            if offset + 8 > len(data):
                raise ValueError(f"Truncated BIQ section header at byte {offset}")
            name = bytes(data[offset:offset + 4]).decode("ascii")
            count = _integer(data, offset + 4)
            offset += 8
            if name == "FLAV":
                if count != 1:
                    raise ValueError("Unsupported flavor group count")
                count = _integer(data, offset)
                offset += 4
            records = sections.setdefault(name, [])
            minimum_size = 264 if name == "FLAV" else 272 if name == "BLDG" else 4
            if not 0 <= count <= (len(data) - offset) // minimum_size:
                raise ValueError(f"Invalid record count in {name}")
            for _ in range(count):
                size = 0
                if name == "FLAV":
                    relationships = _integer(data, offset + 260)
                    if relationships < 0:
                        raise ValueError("Invalid flavor relationship count")
                    size = 264 + relationships * 4
                else:
                    size = 4 + _integer(data, offset)
                if size < minimum_size or offset + size > len(data):
                    raise ValueError(f"Invalid {name} record at byte {offset}")
                records.append(data[offset:offset + size])
                offset += size
            sections[name] = records
        if encoding is None:
            encoding = civ3_encoding(_named_fields(data, sections))
        return cls(_text(data[672:736], encoding), _text(data[32:672], encoding), sections, encoding)

    def resources(self) -> Iterator[tuple[str, int, int, str | None]]:
        techs = self.sections.get("TECH", [])
        for record in self.sections.get("GOOD", []):
            icon = _integer(record, 72)
            prerequisite = _integer(record, 76)
            tech = None
            if 0 <= prerequisite < len(techs):
                tech = _text(techs[prerequisite][4:36], self.encoding)
            yield _text(record[4:28], self.encoding), icon, prerequisite, tech

