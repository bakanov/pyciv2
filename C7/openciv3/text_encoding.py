"""Code pages used by the Western and Cyrillic Civilization III releases."""
from collections.abc import Iterable
from pathlib import Path


def _contains_cyrillic_word(sample: bytes) -> bool:
    # A Cyrillic word must contain at least four letters and no ASCII letters.
    cyrillic_letters = 0
    mixed_word = False
    for byte in sample:
        if byte == 0xA8 or byte == 0xB8 or byte >= 0xC0:
            cyrillic_letters += 1
        elif 65 <= byte <= 90 or 97 <= byte <= 122:
            mixed_word = True
        else:
            if cyrillic_letters >= 4 and not mixed_word:
                return True
            cyrillic_letters = 0
            mixed_word = False
    return cyrillic_letters >= 4 and not mixed_word


def civ3_encoding(samples: Iterable[bytes]) -> str:
    return 'cp1251' if any(_contains_cyrillic_word(sample) for sample in samples) else 'cp1252'


def decode_civ3_text(raw: bytes, encoding: str | None = None, *, errors: str = 'replace') -> str:
    if encoding is None:
        encoding = 'utf-8-sig' if raw.startswith(b'\xef\xbb\xbf') else civ3_encoding((raw,))
    return raw.decode(encoding, errors=errors)


def read_civ3_text(path: Path, encoding: str | None = None, *, errors: str = 'replace') -> str:
    return decode_civ3_text(path.read_bytes(), encoding, errors=errors)
