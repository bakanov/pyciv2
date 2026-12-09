extends CenterContainer

const INK := Color("#392919")
const MARGIN := 18

var header: HBoxContainer
var body: VBoxContainer
var footer: HBoxContainer
var _panel: PanelContainer
var _rows: VBoxContainer
var _scroll: ScrollContainer
var _preferred_width: float


func build(caption: String, preferred_width: float) -> void:
    _preferred_width = preferred_width
    set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    mouse_filter = Control.MOUSE_FILTER_IGNORE
    _panel = PanelContainer.new()
    _panel.name = "Frame"
    var border := StyleBoxFlat.new()
    border.bg_color = Color("#f0e2c4")
    border.border_color = Color("#8c6841")
    border.set_border_width_all(2)
    border.set_corner_radius_all(7)
    border.shadow_color = Color(0.0, 0.0, 0.0, 0.5)
    border.shadow_size = 8
    _panel.add_theme_stylebox_override("panel", border)
    add_child(_panel)

    var margin := MarginContainer.new()
    for side in ["top", "bottom", "left", "right"]:
        margin.add_theme_constant_override("margin_" + side, MARGIN)
    _panel.add_child(margin)
    _rows = VBoxContainer.new()
    _rows.add_theme_constant_override("separation", 13)
    margin.add_child(_rows)

    header = HBoxContainer.new()
    header.name = "Header"
    _rows.add_child(header)
    var title := label(caption, 24)
    title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    title.name = "MenuTitle"
    title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    header.add_child(title)

    _scroll = ScrollContainer.new()
    _scroll.name = "BodyScroll"
    _scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
    _scroll.follow_focus = true
    _rows.add_child(_scroll)
    body = VBoxContainer.new()
    body.name = "Body"
    body.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    body.add_theme_constant_override("separation", 10)
    _scroll.add_child(body)

    footer = HBoxContainer.new()
    footer.name = "Footer"
    footer.alignment = BoxContainer.ALIGNMENT_END
    _rows.add_child(footer)
    resized.connect(_update_size)
    header.minimum_size_changed.connect(_update_size, Object.CONNECT_DEFERRED)
    body.minimum_size_changed.connect(_update_size, Object.CONNECT_DEFERRED)
    footer.minimum_size_changed.connect(_update_size, Object.CONNECT_DEFERRED)
    footer.visibility_changed.connect(_update_size, Object.CONNECT_DEFERRED)
    _update_size.call_deferred()


func _update_size() -> void:
    if is_queued_for_deletion():
        return
    _rows.custom_minimum_size.x = minf(_preferred_width, maxf(0.0, size.x - 64.0))
    _scroll.custom_minimum_size.y = minf(body.get_combined_minimum_size().y, body_height_limit())


func body_height_limit() -> float:
    var chrome := MARGIN * 2.0 + 4.0
    if header.visible:
        chrome += header.get_combined_minimum_size().y + _rows.get_theme_constant("separation")
    if footer.visible:
        chrome += footer.get_combined_minimum_size().y + _rows.get_theme_constant("separation")
    return maxf(32.0, size.y - chrome - 24.0)


func scroll_body() -> ScrollContainer:
    return _scroll


func use_classic_frame(texture: Texture2D, margins: Vector2) -> void:
    if texture == null:
        return
    var border := StyleBoxTexture.new()
    border.texture = texture
    border.texture_margin_left = margins.x
    border.texture_margin_right = margins.x
    border.texture_margin_top = margins.y
    border.texture_margin_bottom = margins.y
    border.axis_stretch_horizontal = StyleBoxTexture.AXIS_STRETCH_MODE_TILE
    border.axis_stretch_vertical = StyleBoxTexture.AXIS_STRETCH_MODE_TILE
    border.set_content_margin_all(2)
    _panel.add_theme_stylebox_override("panel", border)


func label(value: String, font_size := 15) -> Label:
    var control := Label.new()
    control.text = value
    control.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    control.add_theme_font_size_override("font_size", font_size)
    control.add_theme_color_override("font_color", INK)
    return control


func action(parent: Container, caption: String, callback: Callable) -> Button:
    var button := Button.new()
    button.text = caption
    button.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    button.custom_minimum_size.y = 36
    button.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    style_button(button)
    parent.add_child(button)
    button.pressed.connect(callback)
    return button


func bind_cancel(button: BaseButton) -> void:
    var escape := InputEventAction.new()
    escape.action = &"ui_cancel"
    button.shortcut = Shortcut.new()
    button.shortcut.events = [escape]


func style_button(button: BaseButton) -> void:
    for theme_name in ["normal", "hover", "pressed"]:
        var box := StyleBoxFlat.new()
        box.bg_color = Color("#e1caa0") if theme_name == "normal" else Color("#d0ae7c")
        box.border_color = Color("#9b7b52")
        box.set_border_width_all(1)
        box.set_corner_radius_all(4)
        box.set_content_margin_all(7)
        button.add_theme_stylebox_override(theme_name, box)
    for theme_name in ["font_color", "font_hover_color", "font_pressed_color"]:
        button.add_theme_color_override(theme_name, INK)


func action_grid() -> GridContainer:
    var grid := GridContainer.new()
    grid.columns = 2
    grid.add_theme_constant_override("h_separation", 8)
    grid.add_theme_constant_override("v_separation", 8)
    body.add_child(grid)
    return grid
