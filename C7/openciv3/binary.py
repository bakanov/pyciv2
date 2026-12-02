"""Binary representations and bounds-checked field access for Civ III records."""
from dataclasses import dataclass
from struct import pack, unpack


def single_precision(value: float) -> float:
    """Round a value as the C# engine does when storing a float."""
    return float(unpack('<f', pack('<f', value))[0])


@dataclass
class Record:
    data: bytes
    section: str
    encoding: str = "cp1252"

    def bytes(self, offset: int, length: int) -> bytes:
        if min(offset, length) < 0 or offset + length > len(self.data):
            raise ValueError(f"Truncated {self.section} field at byte {offset} (size {length})")
        return bytes(self.data[offset:offset + length])

    def integer(self, offset: int) -> int:
        return int.from_bytes(self.bytes(offset, 4), "little", signed=True)

    def count(self, offset: int, item_size: int) -> int:
        value = self.integer(offset)
        if value < 0 or value * item_size > len(self.data) - offset - 4:
            raise ValueError(f"Invalid {self.section} array length at byte {offset}")
        return value

    def text(self, offset: int, length: int) -> str:
        return self.bytes(offset, length).split(b"\0", 1)[0].decode(self.encoding, errors="replace")

