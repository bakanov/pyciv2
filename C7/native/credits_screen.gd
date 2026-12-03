extends Control

signal closed

const SCROLL_SPEED := 24.0
const MANUAL_PAUSE := 3.0
const NOTICE_MARKUP := "\\[([^\\]\\n]+)\\]\\(([^\\s)]+)\\)|\\*\\*([^*\\n]+)\\*\\*|(?<!\\w)_([^_\\n]+)_(?!\\w)|\\[|\\]"

@onready var scroll: ScrollContainer = %CreditsScroll
@onready var label: RichTextLabel = %CreditsLabel
@onready var back: Button = %Back

var background: Texture2D
var last_position := 0
var remaining_pause := 0.0
var scroll_remainder := 0.0


func _ready() -> void:
    if background != null:
        %Background.texture = background
    label.text = FileAccess.get_file_as_string("res://Text/credits.txt").strip_edges()
    label.text += "\n\n" + format_notices(FileAccess.get_file_as_string("res://Text/NOTICE.md"))
    back.pressed.connect(close)
    back.grab_focus()
    label.meta_clicked.connect(open_link)


func _process(delta: float) -> void:
    var position := scroll.scroll_vertical
    if position != last_position:
        remaining_pause = MANUAL_PAUSE
        scroll_remainder = 0.0
        last_position = position
    if remaining_pause > 0.0:
        remaining_pause -= delta
        return
    scroll_remainder += delta * SCROLL_SPEED
    var pixels := int(scroll_remainder)
    if pixels == 0:
        return
    scroll_remainder -= pixels
    var bar := scroll.get_v_scroll_bar()
    scroll.scroll_vertical = mini(position + pixels, int(bar.max_value - bar.page))
    last_position = scroll.scroll_vertical


func _input(event: InputEvent) -> void:
    if event.is_action_pressed("ui_cancel"):
        get_viewport().set_input_as_handled()
        close()


func close() -> void:
    queue_free()
    closed.emit()


func open_link(meta: Variant) -> void:
    var url := str(meta)
    if url.begins_with("www."):
        url = "https://" + url
    if url.begins_with("https://") or url.begins_with("http://"):
        OS.shell_open(url)


func format_notices(markdown: String) -> String:
    var markup := RegEx.create_from_string(NOTICE_MARKUP)
    var headings := RegEx.create_from_string("^#{1,6}\\s+(.+)$")
    var rows := PackedStringArray()
    for line in markdown.split("\n"):
        var heading := headings.search(line)
        if heading != null:
            rows.append("[b]" + format_inline(heading.get_string(1), markup) + "[/b]")
        elif line.strip_edges() == "---":
            rows.append("")
        else:
            rows.append(format_inline(line.strip_edges(false), markup))
    return "\n".join(rows)


func format_inline(line: String, markup: RegEx) -> String:
    var result := ""
    var position := 0
    for part in markup.search_all(line):
        result += line.substr(position, part.get_start() - position)
        position = part.get_end()
        if not part.get_string(1).is_empty():
            var link := part.get_string(2)
            var text := escape_brackets(part.get_string(1))
            if link.begins_with("www."):
                link = "https://" + link
            if (link.begins_with("https://") or link.begins_with("http://")) and "[" not in link and "]" not in link:
                result += "[url=%s]%s[/url]" % [link, text]
            else:
                result += text
        elif not part.get_string(3).is_empty():
            result += "[b]" + escape_brackets(part.get_string(3)) + "[/b]"
        elif not part.get_string(4).is_empty():
            result += "[i]" + escape_brackets(part.get_string(4)) + "[/i]"
        else:
            result += escape_brackets(part.get_string())
    return result + line.substr(position)


func escape_brackets(text: String) -> String:
    var result := ""
    for character in text:
        match character:
            "[": result += "[lb]"
            "]": result += "[rb]"
            _: result += character
    return result
