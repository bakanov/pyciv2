extends ScrollContainer

signal unit_selected(unit_id: int)

@onready var _grid: GridContainer = $Grid


func clear_units() -> void:
    for cell in _grid.get_children():
        _grid.remove_child(cell)
        cell.queue_free()


func add_unit(unit_id: int, unit_name: String, description: String, base: Texture2D,
        clothing: Texture2D, tint: Color, carrier: bool, selected: bool) -> void:
    var cell := Button.new()
    cell.name = "Unit%d" % unit_id
    cell.custom_minimum_size = Vector2(49, 40)
    cell.focus_mode = Control.FOCUS_NONE
    cell.tooltip_text = description
    cell.clip_text = true
    cell.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    cell.pressed.connect(func() -> void: unit_selected.emit(unit_id))

    var style := StyleBoxFlat.new()
    style.bg_color = Color(0.64, 0.43, 0.21, 0.32) if selected else Color.TRANSPARENT
    if carrier:
        style.set_border_width_all(2)
        style.border_color = tint
    cell.add_theme_stylebox_override("normal", style)
    var hover := style.duplicate() as StyleBoxFlat
    hover.bg_color = Color(0.91, 0.82, 0.63, 0.5)
    cell.add_theme_stylebox_override("hover", hover)
    cell.add_theme_stylebox_override("pressed", hover)
    _grid.add_child(cell)

    if base == null:
        cell.text = unit_name
        return
    _add_layer(cell, "Picture", base, Color.WHITE)
    _add_layer(cell, "Clothing", clothing, tint)


func _add_layer(cell: Button, layer_name: String, texture: Texture2D, tint: Color) -> void:
    var layer := TextureRect.new()
    layer.name = layer_name
    layer.texture = texture
    layer.self_modulate = tint
    layer.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
    layer.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
    layer.mouse_filter = Control.MOUSE_FILTER_IGNORE
    cell.add_child(layer)
    layer.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    layer.offset_left = 3
    layer.offset_top = 3
    layer.offset_right = -3
    layer.offset_bottom = -3
