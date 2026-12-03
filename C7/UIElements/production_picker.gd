extends Panel

signal choice_selected

var estimate_width := 66
@onready var choices: Tree = $Choices


func reset_choices() -> void:
    choices.clear()
    choices.set_column_expand(1, false)
    estimate_width = 66
    choices.set_column_custom_minimum_width(1, estimate_width)
    choices.create_item()


func add_choice(index: int, caption: String, estimate: String, details: String, icon: Texture2D) -> void:
    var row := choices.create_item(choices.get_root())
    row.set_text(0, caption)
    row.set_text(1, estimate)
    var font := choices.get_theme_font("font")
    var font_size := choices.get_theme_font_size("font_size")
    var width := ceili(font.get_string_size(estimate, HORIZONTAL_ALIGNMENT_LEFT, -1, font_size).x) + 10
    estimate_width = maxi(estimate_width, mini(width, 180))
    choices.set_column_custom_minimum_width(1, estimate_width)
    row.set_autowrap_mode(0, TextServer.AUTOWRAP_WORD_SMART)
    row.set_tooltip_text(0, details)
    row.set_tooltip_text(1, details)
    row.set_text_alignment(1, HORIZONTAL_ALIGNMENT_RIGHT)
    row.set_custom_minimum_height(39)
    row.set_metadata(0, index)
    if icon != null:
        row.set_icon(0, icon)
        row.set_icon_max_width(0, 32)


func show_empty_if_needed() -> void:
    if choices.get_root().get_first_child() != null:
        return
    var row := choices.create_item(choices.get_root())
    row.set_text(0, "No production available")
    row.set_selectable(0, false)
    row.set_selectable(1, false)


func selected_index() -> int:
    var row := choices.get_selected()
    if row == null or row.get_metadata(0) == null:
        return -1
    return row.get_metadata(0)


func _on_item_selected() -> void:
    if selected_index() >= 0:
        choice_selected.emit()
