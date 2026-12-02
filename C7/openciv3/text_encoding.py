"""Code pages used by the Western and Cyrillic Civilization III releases."""
from collections.abc import Iterable
from pathlib import Path
import re


# Western text normally mixes accented and ASCII letters in a word. A run
# made entirely of Cyrillic letter bytes distinguishes the localized files.
_CYRILLIC_WORD = re.compile(
    rb'(?<![A-Za-z\xa8\xb8\xc0-\xff])[\xa8\xb8\xc0-\xff]{4,}(?![A-Za-z\xa8\xb8\xc0-\xff])'
)


def civ3_encoding(samples: Iterable[bytes]) -> str:
    return 'cp1251' if any(_CYRILLIC_WORD.search(sample) for sample in samples) else 'cp1252'


def read_civ3_text(path: Path, encoding: str | None = None, *, errors: str = 'replace') -> str:
    raw = path.read_bytes()
    if encoding is None:
        encoding = 'utf-8-sig' if raw.startswith(b'\xef\xbb\xbf') else civ3_encoding((raw,))
    return raw.decode(encoding, errors=errors)
