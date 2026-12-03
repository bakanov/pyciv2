extends PanelContainer

var shell: Node
var heading: Label
var roster: HBoxContainer
var orders: HBoxContainer
var choices: OptionButton
var apply: Button
var current: Array = []


func build(host: Node) -> void:
    shell = host
    name = "TransportPanel"
    set_anchors_and_offsets_preset(Control.PRESET_BOTTOM_RIGHT)
    offset_left = -296
    offset_top = -339
    offset_right = -20
    offset_bottom = -222
    var style := StyleBoxFlat.new()
    style.bg_color = Color("#eedbb7")
    style.border_color = Color("#7d5d30")
    style.set_border_width_all(2)
    style.set_content_margin_all(10)
    add_theme_stylebox_override("panel", style)
    var spec: Dictionary = shell.hud_art.get("transport_infobox", {}).get("box", {})
    var art: Texture2D = shell.hud_texture(spec)
    if art != null:
        var frame := StyleBoxTexture.new()
        frame.texture = art
        frame.set_texture_margin_all(10)
        frame.set_content_margin_all(14)
        frame.set_content_margin(SIDE_LEFT, 35)
        frame.set_content_margin(SIDE_RIGHT, 29)
        add_theme_stylebox_override("panel", frame)
    var rows := VBoxContainer.new()
    rows.add_theme_constant_override("separation", 4)
    add_child(rows)
    heading = Label.new()
    heading.name = "TransportCapacity"
    heading.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    heading.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    heading.add_theme_font_size_override("font_size", 13)
    heading.add_theme_color_override("font_color", Color("#352717"))
    rows.add_child(heading)

    var scroll := ScrollContainer.new()
    scroll.name = "CargoScroll"
    scroll.vertical_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
    scroll.custom_minimum_size.y = 56
    scroll.follow_focus = true
    rows.add_child(scroll)
    roster = HBoxContainer.new()
    roster.name = "CargoRoster"
    scroll.add_child(roster)

    orders = HBoxContainer.new()
    orders.alignment = BoxContainer.ALIGNMENT_CENTER
    rows.add_child(orders)
    choices = OptionButton.new()
    choices.name = "CargoChoices"
    choices.fit_to_longest_item = false
    choices.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    choices.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    choices.custom_minimum_size.x = 100
    style_button(choices)
    orders.add_child(choices)
    apply = shell.hud_button(orders, "", apply_order)
    apply.name = "TransportOrder"
    apply.custom_minimum_size.x = 78
    style_button(apply)
    apply.add_theme_constant_override("icon_max_width", 22)
    hide()


func update_transport(unit_data: Dictionary, moving: bool) -> void:
    var data: Dictionary = unit_data.get("transport", {})
    if data.is_empty() or moving:
        hide()
        current.clear()
        return
    var turn := int(unit_data.turn)
    var selected := int(unit_data.selected)
    var snapshot: Array = [turn, selected, data]
    if snapshot == current:
        return
    current = snapshot
    for member in roster.get_children():
        roster.remove_child(member)
        member.queue_free()
    var members: Array = data.members
    var scroll := roster.get_parent() as ScrollContainer
    scroll.visible = not members.is_empty()
    heading.text = "Choose a transport" if members.is_empty() else "%s  ·  %d/%d" % [
        members[0][1], members.size() - 1, int(data.capacity)]
    for index in members.size():
        add_member(members[index], turn, selected, index == 0)
    var earlier_choice := choices.get_selected_id()
    choices.clear()
    for carrier in data.choices:
        choices.add_item(carrier[1], int(carrier[0]))
    var previous := choices.get_item_index(earlier_choice)
    if previous >= 0:
        choices.select(previous)
    choices.visible = data.action == "Load"
    orders.visible = not str(data.action).is_empty()
    apply.text = str(data.action)
    apply.tooltip_text = "Board the selected carrier (L)" if data.action == "Load" else "Unload the selected cargo (U)"
    var icon := "unit_load" if data.action == "Load" else "unit_unload"
    apply.icon = shell.hud_texture(shell.hud_art.get("ui", {}).get("unit_control", {}).get(icon, {}).get("normal", {}))
    if members.is_empty():
        offset_top = -297
    else:
        offset_top = -354 if orders.visible else -328
    show()


func add_member(member: Array, turn: int, selected: int, carrier: bool) -> void:
    var unit := int(member[0])
    var button := Button.new()
    button.name = "CargoUnit_%d" % unit
    button.custom_minimum_size = Vector2(49, 45)
    button.tooltip_text = str(member[1]) + (" (carrier)" if carrier else " (passenger)")
    button.pressed.connect(func():
        if unit != selected:
            shell.select_cargo_unit(turn, selected, unit))
    style_button(button)
    if unit == selected:
        button.add_theme_stylebox_override("normal", button.get_theme_stylebox("pressed"))
    roster.add_child(button)

    var art: Dictionary = shell.game.unit_portrait(unit, int(member[2]), int(member[3]))
    var base := art.get("base") as Texture2D
    if base == null:
        button.text = str(member[1]).left(12)
        button.add_theme_font_size_override("font_size", 10)
        button.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
        return
    add_layer(button, base, Color.WHITE)
    add_layer(button, art.get("clothing") as Texture2D, art.get("tint", Color.WHITE))


func style_button(button: BaseButton) -> void:
    for state in ["normal", "hover", "pressed"]:
        var box := StyleBoxFlat.new()
        box.bg_color = Color("#e8d4a9") if state == "normal" else Color("#d8ad67")
        box.border_color = Color("#957346")
        box.set_border_width_all(1)
        box.set_corner_radius_all(3)
        box.set_content_margin_all(4)
        button.add_theme_stylebox_override(state, box)
    for state in ["font_color", "font_hover_color", "font_pressed_color", "font_focus_color"]:
        button.add_theme_color_override(state, Color("#352717"))


func add_layer(button: Button, art: Texture2D, tint: Color) -> void:
    if art == null:
        return
    var image := TextureRect.new()
    image.texture = art
    image.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
    image.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
    image.mouse_filter = Control.MOUSE_FILTER_IGNORE
    image.modulate = tint
    button.add_child(image)
    image.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)


func handle_key(key: Key) -> bool:
    if not is_visible_in_tree() or not orders.visible:
        return false
    if (key == KEY_L and apply.text == "Load") or (key == KEY_U and apply.text == "Unload"):
        apply_order()
        return true
    return false

func apply_order() -> void:
    if current.is_empty():
        return
    var action: String = current[2].action
    var carrier := choices.get_selected_id() if action == "Load" else -1
    shell.issue_cargo_order(int(current[0]), int(current[1]), action, carrier)
