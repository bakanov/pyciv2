"""Typed reader for Civ III Civilopedia text and scenario overrides."""
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from .text_encoding import read_civ3_text


def _partition(text: str, separator: str) -> tuple[str, str, str]:
    position = text.find(separator)
    if position < 0:
        return text, '', ''
    return text[:position], separator, text[position + len(separator):]


def _format_links(text: str) -> str:
    pieces: list[str] = []
    remaining = text
    while '$LINK<' in remaining:
        prefix, _, found = _partition(remaining, '$LINK<')
        label, equal, target = _partition(found, '=')
        key, end, tail = _partition(target, '>')
        if equal and end and label and key and '<' not in label and '>' not in label:
            pieces.append(prefix + f'[{label}](key:{key.strip()})')
            remaining = tail
        else:
            pieces.append(prefix + '$LINK<')
            remaining = found
    pieces.append(remaining)
    return ''.join(pieces)


def _plain(text: str) -> str:
    text = text.removeprefix('## ').replace('\n## ', '\n')
    pieces: list[str] = []
    remaining = text
    while '[' in remaining:
        prefix, _, found = _partition(remaining, '[')
        label, end, target = _partition(found, ']')
        key, close, tail = _partition(target, ')')
        if label and end and key.startswith('(key:') and len(key) > 5 and close:
            pieces.append(prefix + label)
            remaining = tail
        else:
            pieces.append(prefix + '[')
            remaining = found
    pieces.append(remaining)
    return ''.join(pieces)


@dataclass
class CodexEntry:
    display_name: str = ''
    body: str = ''
    description: str = ''

    @property
    def summary(self) -> str:
        paragraph = _partition(self.body or self.description, '\n\n')[0]
        return _plain(paragraph)

    @property
    def article(self) -> str:
        return _plain('\n\n'.join([part for part in (self.body, self.description) if part]))


def _flush(entry: CodexEntry, paragraph: list[str], description: bool) -> CodexEntry:
    if paragraph:
        content = _format_links(' '.join(paragraph))
        if content.startswith('{') and content.endswith('}') and len(content) > 2 and '\t' not in content:
            content = '## ' + content[1:-1].strip()
        if description:
            entry.description = entry.description + '\n\n' + content if entry.description else content
        else:
            entry.body = entry.body + '\n\n' + content if entry.body else content
    return entry


@dataclass
class Codex:
    entries: dict[str, CodexEntry] = field(default_factory=dict)
    concept_keys: list[str] = field(default_factory=list)

    @classmethod
    def parse(cls, text: str) -> 'Codex':
        entries: dict[str, CodexEntry] = {}
        concept_keys: list[str] = []
        key = ''
        entry = CodexEntry()
        paragraph: list[str] = []
        description = False
        concepts = False

        for line in text.splitlines():
            if line.startswith(';') or not line.strip():
                continue
            if line.startswith('#'):
                if key:
                    entries[key] = _flush(entry, paragraph, description)
                paragraph = []
                key = line[1:].strip()
                concepts = key == 'GAME_CONCEPTS_KEYS'
                description = key.startswith('DESC_')
                key = '' if concepts else key.removeprefix('DESC_').strip()
                entry = entries.get(key, CodexEntry())
            elif concepts:
                concept_keys.append(line.strip())
            elif key:
                if line.startswith('^'):
                    entry = _flush(entry, paragraph, description)
                    paragraph = [line[1:]] if len(line) > 1 else []
                elif not (description or paragraph or entry.body or entry.display_name):
                    entry.display_name = line.strip()
                else:
                    paragraph.append(line)
        if key:
            entries[key] = _flush(entry, paragraph, description)
        entries = {item_key: item for item_key, item in entries.items()
                   if item.display_name or item.body or item.description}
        return cls(entries, concept_keys)

    @classmethod
    def load_layers(cls, paths: Iterable[Path], encoding: str | None = None) -> 'Codex':
        codex = cls()
        for path in paths:
            source = cls()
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
