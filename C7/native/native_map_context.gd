extends Node

const TERRAIN_INFO = preload("res://UIElements/tile_info.tscn")

var shell: Node
var menu: PopupMenu
var terrain_info: Control
var actions: Array[Callable] = []
var hovered_point := Vector2.ZERO
var inspected_tile := Vector2i.ZERO


func _ready() -> void:
    menu = PopupMenu.new()
    menu.name = "MapContext"
    var parchment := StyleBoxFlat.new()
    parchment.bg_color = Color("#f1e4c6")
    parchment.border_color = Color("#927550")
    parchment.set_border_width_all(1)
    parchment.set_content_margin_all(5)
    menu.add_theme_stylebox_override("panel", parchment)
    var selected := parchment.duplicate() as StyleBoxFlat
    selected.bg_color = Color("#725333")
    menu.add_theme_stylebox_override("hover", selected)
    menu.add_theme_color_override("font_color", Color("#30241a"))
    menu.add_theme_color_override("font_hover_color", Color("#fff3d4"))
    menu.add_theme_color_override("font_disabled_color", Color("#786547"))
    menu.add_theme_font_size_override("font_size", 14)
    add_child(menu)
    menu.id_pressed.connect(func(id: int):
        var action := actions[id]
        action.call_deferred()
    )
    var overlay := CanvasLayer.new()
    overlay.layer = 3
    add_child(overlay)
    terrain_info = TERRAIN_INFO.instantiate() as Control
    overlay.add_child(terrain_info)
    terrain_info.visibility_changed.connect(func():
        if not terrain_info.visible:
            shell.game.get_node("Map").clear_tile_info_focus()
    )
    terrain_info.resized.connect(refresh_terrain_layout)
    var atlas: Node = shell.hud_atlas
    terrain_info.get_node("Box/Background").texture = atlas.load_classic("Art/TileInfo.pcx", Rect2(), false, false)
    var close := terrain_info.get_node("Box/Close") as TextureButton
    var path := "Art/X-o_ALLstates-sprite.pcx"
    close.texture_normal = atlas.load_classic(path, Rect2(21, 1, 15, 19), false, false)
    close.texture_hover = atlas.load_classic(path, Rect2(57, 1, 15, 19), false, false)
    close.texture_pressed = atlas.load_classic(path, Rect2(93, 1, 15, 19), false, false)


func open(x: int, y: int, position: Vector2, shift: bool, alt: bool) -> void:
    var data: Variant = JSON.parse_string(shell.game.map_context_data(x, y))
    if not data is Dictionary:
        return
    var tile := Vector2i(x, y)
    hovered_point = position
    if data.is_empty() or alt:
        show_terrain(data, tile)
        return
    var city: Variant = data.city
    if shift and city is Dictionary:
        show_map_production(int(city.id), int(data.turn))
        return
    var foreign_city: Variant = data.foreign_city
    var foreign_units: Array = data.foreign_units
    if data.units.is_empty() and city == null and foreign_city == null and foreign_units.is_empty():
        show_terrain(data, tile)
        return

    menu.clear()
    actions.clear()
    add_action("Terrain Info", func(): show_terrain(data, tile))
    if not data.units.is_empty():
        menu.add_separator()
        add_stack_rows(data.units, tile, int(data.turn))
        var seizure: Variant = data.get("seizure")
        if seizure is Dictionary:
            add_action(str(seizure.label),
                seize_treasure.bind(tile, int(seizure.escort), int(seizure.prize), int(data.turn)))
        for verb in ["fortify", "wake"]:
            var count := int(data[verb])
            if count > 1:
                add_action("%s All (%d units)" % [str(verb).capitalize(), count],
                    apply_stack_order.bind(tile, verb, int(data.turn)))
    if city is Dictionary:
        menu.add_separator()
        add_action("Zoom to %s" % city.name, func(): open_city(int(city.id), int(data.turn)))
        add_action("Change Production", func(): show_map_production(int(city.id), int(data.turn)))
        add_action("Hurry Production…", func(): show_city_order(int(city.id), int(data.turn), false))
        add_action("Abandon City…", func(): show_city_order(int(city.id), int(data.turn), true))
    if foreign_city is Dictionary or not foreign_units.is_empty():
        menu.add_separator()
        if foreign_city is Dictionary:
            add_action("%s  ·  %s" % [foreign_city.name, foreign_city.civilization], Callable(), false)
        for unit in foreign_units:
            var nationality := "" if str(unit.civilization).is_empty() else str(unit.civilization) + " "
            var title := "%s%s" % [nationality, unit.description]
            var icon: Texture2D = shell.native_interface.unit_stack_texture(int(unit.icon))
            add_action(title, Callable(), false, icon)
        for contact in data.contacts:
            add_action("Contact %s" % contact.name, func(): contact_civilization(data, contact))
    if bool(data.active) and int(shell.unit_data.get("selected", -1)) >= 0:
        menu.add_separator()
        add_action("Move Here", func():
            var current: Variant = JSON.parse_string(shell.game.map_context_data(int(data.x), int(data.y)))
            if current is Dictionary and current.get("turn", -1) == data.turn:
                shell.game.map_clicked(int(data.x), int(data.y), 2)
        )
    menu.reset_size()
    menu.popup_on_parent(Rect2i(Vector2i(position), Vector2i.ZERO))


func add_stack_rows(units: Array, tile: Vector2i, turn: int) -> void:
    var listed: Dictionary = {}
    for unit in units:
        listed[int(unit.id)] = true
    var roots: Array = []
    var cargo: Dictionary = {}
    for unit in units:
        if unit.carrier != null and listed.has(int(unit.carrier)):
            var carrier := int(unit.carrier)
            if not cargo.has(carrier):
                cargo[carrier] = []
            cargo[carrier].append(unit)
        else:
            roots.append(unit)
    add_stack_group(roots, cargo, tile, turn, "")


func add_stack_group(units: Array, cargo: Dictionary, tile: Vector2i, turn: int, indent: String) -> void:
    for unit in units:
        var id := int(unit.id)
        var icon: Texture2D = shell.native_interface.unit_stack_texture(int(unit.icon))
        if unit.get("treasure", false):
            add_action(indent + str(unit.name), Callable(), false, icon)
        else:
            var order := "Wake" if unit.fortified else "Activate"
            var title := "%s%s %s" % [indent, order, unit.description]
            add_action(title, activate_unit.bind(tile, id, turn), bool(unit.can_activate), icon)
        if cargo.has(id):
            add_stack_group(cargo[id], cargo, tile, turn, indent + "    ")


func add_action(title: String, action: Callable, enabled := true, icon: Texture2D = null) -> void:
    var id := actions.size()
    actions.append(action)
    if icon == null:
        menu.add_item(title, id)
    else:
        menu.add_icon_item(icon, title, id)
        menu.set_item_icon_max_width(menu.item_count - 1, 25)
    menu.set_item_disabled(menu.item_count - 1, not enabled)


func refresh_terrain_layout() -> void:
    if terrain_info.visible:
        var data: Variant = JSON.parse_string(shell.game.map_context_data(inspected_tile.x, inspected_tile.y))
        if data is Dictionary:
            show_terrain(data, inspected_tile)


func show_terrain(data: Dictionary, tile: Vector2i) -> void:
    inspected_tile = tile
    var map: Node = shell.game.get_node("Map")
    var position: Vector2 = map.tile_screen_position_near(tile.x, tile.y, hovered_point)
    var zoom: float = map.camera_zoom()
    var yields: Array = data.get("yields", [])
    var values := ""
    if yields.size() == 3:
        values = "Food: %d\nShields: %d\nGold: %d" % [int(yields[0]), int(yields[1]), int(yields[2])]
    var anchor: Vector2 = terrain_info.show_tile(position, zoom, data.get("terrain", ""), data.get("overlay", ""),
        data.get("resource", ""), values, "\n".join(PackedStringArray(data.get("notes", []))))
    map.set_tile_info_focus(tile.x, tile.y, anchor)


func current_city(city: int, turn: int) -> Dictionary:
    var data: Variant = JSON.parse_string(shell.game.city_interface(city))
    if data is Dictionary and int(data.turn) == turn:
        return data
    show_notice("The city is no longer available on this turn.")
    return {}


func open_city(city: int, turn: int) -> void:
    if current_city(city, turn).is_empty():
        return
    shell.selected_city = city
    shell.selected_resident = 0
    shell.show_production()


func show_map_production(city: int, turn: int) -> void:
    var data := current_city(city, turn)
    if data.is_empty():
        return
    var popup := PopupPanel.new()
    popup.name = "MapProduction"
    var area := Vector2i(375, 357)
    popup.min_size = area
    popup.add_theme_stylebox_override("panel", StyleBoxEmpty.new())
    add_child(popup)
    var picker: Panel = shell.native_interface.create_production_picker(popup, data,
        func(city_id: int, choice: String):
            popup.hide()
            if current_city(city_id, turn).is_empty():
                return
            var result: String = shell.game.choose_city_production(city_id, choice)
            if result.begins_with("Native command error: "):
                show_notice(result.trim_prefix("Native command error: "))
    )
    picker.get_node("Heading").text = "Change production  ·  " + str(data.name)
    popup.popup_hide.connect(popup.queue_free)
    popup.popup_on_parent(Rect2i(Vector2i(hovered_point), area))


func show_city_order(city: int, turn: int, abandon: bool) -> void:
    var data := current_city(city, turn)
    if data.is_empty():
        return
    if abandon:
        shell.native_interface.confirm_city_abandonment(data, true)
    else:
        shell.native_interface.confirm_city_hurry(data, true)


func activate_unit(tile: Vector2i, unit: int, turn: int) -> void:
    if not issue_order("mapactivate %d %d %d %d" % [tile.x, tile.y, unit, turn]).is_empty():
        shell.selected_worker_clicked()
        shell.refresh_selected_unit()
        reopen_stack_if_shift_held(tile)


func apply_stack_order(tile: Vector2i, verb: String, turn: int) -> void:
    if not issue_order("mapstack %d %d %s %d" % [tile.x, tile.y, verb, turn]).is_empty():
        reopen_stack_if_shift_held(tile)


func seize_treasure(tile: Vector2i, escort: int, prize: int, turn: int) -> void:
    var message := issue_order("mapseize %d %d %d %d %d" % [tile.x, tile.y, escort, prize, turn])
    if not message.is_empty():
        shell.refresh_unit_hud()
        shell.show_hud_notice(message)


func reopen_stack_if_shift_held(tile: Vector2i) -> void:
    if Input.is_key_pressed(KEY_SHIFT) and not shell.native_interface.visible:
        shell.refresh_unit_hud()
        open(tile.x, tile.y, hovered_point, false, false)


func issue_order(command: String) -> String:
    var output: String = shell.game.command(command)
    var result := output.get_slice("\n", 0)
    if result.begins_with("Native command error: "):
        show_notice(result.trim_prefix("Native command error: "))
        return ""
    return result


func contact_civilization(data: Dictionary, contact: Dictionary) -> void:
    var command := "mapcontact %d %d %d %d" % [int(data.x), int(data.y), int(contact.id), int(data.turn)]
    var response: String = shell.game.command(command)
    var message := response.get_slice("\n", 0)
    if message == "Audience granted":
        shell.show_diplomacy(str(contact.name))
    elif message.begins_with("Audience refused: "):
        show_notice(message.trim_prefix("Audience refused: "), "Foreign Advisor")
    else:
        show_notice(message.trim_prefix("Native command error: "))


func show_notice(message: String, title := "Map order") -> void:
    var dialog := AcceptDialog.new()
    dialog.title = title
    dialog.dialog_text = message
    add_child(dialog)
    dialog.confirmed.connect(dialog.queue_free)
    dialog.canceled.connect(dialog.queue_free)
    dialog.popup_centered()
