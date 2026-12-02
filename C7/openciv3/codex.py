"""Typed reader for Civ III Civilopedia text and scenario overrides."""
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
import re

from .text_encoding import read_civ3_text

_LINK = re.compile(r'\$LINK<([^=<>]+)=([^>]+)>')
_MARKDOWN_LINK = re.compile(r'\[([^\]]+)\]\(key:[^)]+\)')


@dataclass
class CodexEntry:
    display_name: str = ''
    body: str = ''
    description: str = ''

    @property
    def summary(self) -> str:
        paragraph = (self.body or self.description).partition('\n\n')[0]
        return self._plain(paragraph)

    @property
    def article(self) -> str:
        return self._plain('\n\n'.join(filter(None, (self.body, self.description))))

    @staticmethod
    def _plain(text: str) -> str:
        return _MARKDOWN_LINK.sub(r'\1', text.removeprefix('## ').replace('\n## ', '\n'))


@dataclass
class Codex:
    entries: dict[str, CodexEntry] = field(default_factory=dict)
    concept_keys: list[str] = field(default_factory=list)

    @classmethod
    def parse(cls, text: str) -> 'Codex':
        codex = cls()
        entry: CodexEntry | None = None
        paragraph: list[str] = []
        description = concepts = False

        def flush() -> None:
            if entry is None or not paragraph:
                return
            content = _LINK.sub(lambda match: f'[{match[1]}](key:{match[2].strip()})', ' '.join(paragraph))
            if content.startswith('{') and content.endswith('}') and len(content) > 2 and '\t' not in content:
                content = '## ' + content[1:-1].strip()
            if description:
                entry.description = '\n\n'.join(filter(None, (entry.description, content)))
            else:
                entry.body = '\n\n'.join(filter(None, (entry.body, content)))
            paragraph.clear()

        for line in text.splitlines():
            if line.startswith(';') or not line.strip():
                continue
            if line.startswith('#'):
                flush()
                key = line[1:].strip()
                concepts = key == 'GAME_CONCEPTS_KEYS'
                description = key.startswith('DESC_')
                entry = None if concepts else codex.entries.setdefault(key.removeprefix('DESC_').strip(), CodexEntry())
            elif concepts:
                codex.concept_keys.append(line.strip())
            elif entry is not None:
                if line.startswith('^'):
                    flush()
                    if line[1:]:
                        paragraph.append(line[1:])
                elif not (description or paragraph or entry.body or entry.display_name):
                    entry.display_name = line.strip()
                else:
                    paragraph.append(line)
        flush()
        codex.entries = {key: item for key, item in codex.entries.items()
                         if item.display_name or item.body or item.description}
        return codex

    @classmethod
    def load_layers(cls, paths: Iterable[Path], encoding: str | None = None) -> 'Codex':
        codex = cls()
        for path in paths:
            try:
                source = cls.parse(read_civ3_text(path, encoding))
            except OSError:
                continue
            for key, entry in source.entries.items():
                codex.entries.setdefault(key, entry)
            for key in source.concept_keys:
                if key not in codex.concept_keys:
                    codex.concept_keys.append(key)
        return codex
