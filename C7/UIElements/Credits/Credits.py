import re
from typing import cast

from py4godot.classes import gdclass
from py4godot.classes.FileAccess import FileAccess
from py4godot.classes.Node2D import Node2D
from py4godot.classes.RichTextLabel import RichTextLabel


INLINE_MARKUP = re.compile(r'\[([^\]\n]+)\]\(([^\s)]+)\)|\*\*([^*\n]+)\*\*|(?<!\w)_([^_\n]+)_(?!\w)|\[|\]')
HEADING = re.compile(r'^#{1,6}\s+(.*)$')
ESCAPE_BBCODE = str.maketrans({'[': '[lb]', ']': '[rb]'})


def credits_bbcode(markdown: str) -> str:
    """Format the headings, links, and emphasis used in the credits documents."""
    def inline(match: re.Match[str]) -> str:
        if match[1] is not None:
            label, target = match[1].translate(ESCAPE_BBCODE), match[2]
            if target.startswith('www.'):
                target = 'https://' + target
            if target.startswith(('https://', 'http://')) and not any(c in target for c in '[]'):
                return f'[url={target}]{label}[/url]'
            return label
        if match[3] is not None:
            return '[b]' + match[3].translate(ESCAPE_BBCODE) + '[/b]'
        if match[4] is not None:
            return '[i]' + match[4].translate(ESCAPE_BBCODE) + '[/i]'
        return '[lb]' if match[0] == '[' else '[rb]'

    rows = []
    for line in markdown.splitlines():
        heading = HEADING.match(line)
        if heading is not None:
            rows.append('[b]' + INLINE_MARKUP.sub(inline, heading[1]) + '[/b]')
        elif line.strip() == '---':
            rows.append('')
        else:
            rows.append(INLINE_MARKUP.sub(inline, line.rstrip()))
    return '\n'.join(rows)


def read_text(paths: list[str], fallback: str) -> str:
    for path in paths:
        if FileAccess.file_exists(path):
            return str(FileAccess.get_file_as_string(path))
    return fallback


@gdclass
class Credits(Node2D):
    def _ready(self) -> None:
        label = cast(RichTextLabel, self.get_node("CreditsScrollContainer/CreditsContainer/CreditsLabel"))
        text = "\n".join([
            read_text(["res://Text/credits.txt"], "Could not load credits file"),
            credits_bbcode(read_text(["res://Text/asset_credits.md"], "Could not load asset credits file")),
            credits_bbcode(read_text(["res://NOTICE.md", "res://../NOTICE.md", "res://Text/NOTICE.md"],
                                     "Could not load licences text file")),
            "[center]" + "\n" * 31 + "[b]YUMBO?[/b]" + "\n" * 17 + "[/center]",
        ])
        label.text = text

    def return_to_menu(self) -> None:
        self.get_tree().change_scene_to_file("res://UIElements/MainMenu/main_menu.tscn")
