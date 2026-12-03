extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func settle() -> void:
    for frame in range(5):
        await process_frame


func unit_line(game: Node, name: String) -> String:
    for line in game.command("units").split("\n", false):
        if line.contains(name):
            return line.strip_edges()
    return ""


func unit_id(game: Node, name: String) -> int:
    var line := unit_line(game, name)
    return -1 if line.is_empty() else int(line.trim_prefix("*").strip_edges().get_slice(" ", 0))


func click_at(point: Vector2, button: MouseButton) -> void:
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = point
        event.global_position = point
        event.button_index = button
        event.pressed = pressed
        root.push_input(event)
        await process_frame


func press_key(key: Key) -> void:
    var keyboard := InputEventKey.new()
    keyboard.keycode = key
    keyboard.pressed = true
    root.push_input(keyboard)


func capture(name: String) -> void:
    var destination := OS.get_environment("OPENCIV3_TRANSPORT_CHECK")
    if not destination.is_empty() and DisplayServer.get_name() != "headless":
        RenderingServer.force_draw()
        root.get_texture().get_image().save_png(destination.path_join(name + ".png"))


func run() -> void:
    root.size = Vector2i(1152, 768)
    var path := OS.get_environment("OPENCIV3_TEST_TRANSPORT")
    if not check(FileAccess.file_exists(path), "Set OPENCIV3_TEST_TRANSPORT to a unit interface fixture"):
        return
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    var error: String = shell.open_campaign(path)
    if not check(error.is_empty(), error):
        return
    var game: Node = shell.game
    var passenger := unit_id(game, "Cargo Scout")
    var second := unit_id(game, "Second Transport")
    var aircraft := unit_id(game, "Test Aircraft")
    if not check(passenger >= 0 and second >= 0 and aircraft >= 0, "Fixture units are missing"):
        return
    game.command("select %d" % passenger)
    shell.refresh_unit_hud()
    await settle()
    var panel: PanelContainer = shell.transport_panel
    var choices := panel.find_child("CargoChoices", true, false) as OptionButton
    var order := panel.find_child("TransportOrder", true, false) as Button
    if not check(panel.visible and choices.item_count == 2 and order.text == "Load", "Carrier choices are missing"):
        return
    choices.select(choices.get_item_index(second))
    order.pressed.emit()
    await settle()
    var carrier: Dictionary = JSON.parse_string(game.unit_interface()).transport
    if not check(int(carrier.members[0][0]) == second and carrier.members.size() == 2,
            "The chosen carrier did not receive the passenger: " + str(carrier)):
        return
    capture("transport-roster")
    var cargo_tile := Vector2i(int(shell.unit_data.x), int(shell.unit_data.y))
    game.center_on_tile(cargo_tile.x, cargo_tile.y)
    await settle()
    await click_at(root.get_visible_rect().get_center(), MOUSE_BUTTON_RIGHT)
    await settle()
    var stack_menu: PopupMenu = shell.map_context.menu
    var carrier_row := -1
    var cargo_row := -1
    var rows: Array[String] = []
    for index in stack_menu.item_count:
        var title := stack_menu.get_item_text(index)
        rows.append(title)
        if "Second Transport (" in title:
            carrier_row = index
        if "Cargo Scout (" in title:
            cargo_row = index
    if not check(stack_menu.visible and carrier_row >= 0 and cargo_row == carrier_row + 1
            and rows[cargo_row].begins_with("    "), "Cargo was not grouped immediately under its selected carrier: %s" % [rows]):
        return
    capture("transport-stack")
    stack_menu.hide()
    await settle()
    shell.show_production()
    await settle()
    var garrison := shell.native_interface.find_child("CityGarrison", true, false) as ItemList
    var scout := ""
    var ship_details := ""
    for row in garrison.item_count:
        var title := garrison.get_item_text(row)
        if title.begins_with("Cargo Scout"):
            scout = garrison.get_item_tooltip(row)
        elif title.begins_with("Second Transport"):
            ship_details = garrison.get_item_tooltip(row)
    if not check("Cargo Scout (0.0.1/1)\nAboard Second Transport" == scout
            and "3/3 Second Transport (1(1).1.3/3)" in ship_details,
            "The city garrison lost a loaded unit or its carrier's combat details: %s | %s" % [scout, ship_details]):
        return
    capture("garrison-passengers")
    shell.native_interface.close_city()
    await settle()
    var ship := panel.find_child("CargoUnit_%d" % second, true, false) as Button
    var old_turn := int(shell.unit_data.turn)
    ship.pressed.emit()
    await settle()
    if not check(int(shell.unit_data.selected) == second and order.text == "Unload", "The carrier roster did not select the ship"):
        return
    var stale: String = game.command("transport-order %d %d Unload -1" % [old_turn, passenger])
    if not check("The selected unit or turn has changed" in stale, "A stale button unloaded another unit"):
        return
    press_key(KEY_U)
    await settle()
    var unloaded: Dictionary = JSON.parse_string(game.unit_interface()).transport
    if not check(unloaded.members.size() == 1, "The passenger remained aboard"):
        return

    game.command("select %d" % aircraft)
    shell.refresh_unit_hud()
    shell.center_selected_unit()
    await settle()
    var report: Dictionary = JSON.parse_string(game.advisor_interface("rebase", ""))
    var target := Vector2i(-1, -1)
    for base in report.targets:
        if base[2] == "Neapolis":
            target = Vector2i(int(base[0]), int(base[1]))
    var target_names: Array = report.targets.map(func(base): return base[2])
    if not check("Air Carrier" in target_names and "airfield" in target_names, "Missing carrier or airfield marker"):
        return
    var rebase: Button = shell.unit_buttons.rebase
    if not check(target.x >= 0 and rebase.visible, "No rebase control or legal destination"):
        return
    var map: Node = game.get_node("Map")
    rebase.pressed.emit()
    await settle()
    if not check(map.rebase_active() and map.rebase_target_count() == report.targets.size(), "Legal targets were not marked"):
        return
    var origin := root.get_visible_rect().get_center()
    await click_at(origin, MOUSE_BUTTON_LEFT)
    if not check(map.rebase_active(), "An invalid target closed the rebase preview"):
        return
    await click_at(origin, MOUSE_BUTTON_RIGHT)
    if not check(not map.rebase_active() and not shell.map_context.menu.visible, "Canceling rebase opened map inspection"):
        return
    var world: Array = JSON.parse_string(game.debug_render_inputs()).map.world
    if not check(world[2], "The rebase fixture needs an east–west map seam"):
        return
    var width := int(world[0])
    rebase.pressed.emit()
    game.center_on_tile(target.x + width, target.y)
    await settle()
    var hover := InputEventMouseMotion.new()
    hover.position = root.get_visible_rect().get_center()
    root.push_input(hover)
    if not check(str(map.rebase_hint()).begins_with("Rebase to Neapolis"),
            "The marked city across the map seam did not respond to hover"):
        return
    capture("rebase-targets")
    await click_at(root.get_visible_rect().get_center(), MOUSE_BUTTON_LEFT)
    if not check(not map.rebase_active() and ("(%3d,%3d)" % [target.x, target.y]) in unit_line(game, "Test Aircraft"),
            "The aircraft did not arrive at the marked destination: " + unit_line(game, "Test Aircraft")):
        return
    var carrier_id := unit_id(game, "Air Carrier")
    var reserve := unit_id(game, "Reserve Aircraft")
    game.command("select %d" % reserve)
    shell.refresh_unit_hud()
    var carried_report: Dictionary = JSON.parse_string(game.advisor_interface("rebase", ""))
    var sea := Vector2i(-1, -1)
    for base in carried_report.targets:
        if base[2] == "Air Carrier":
            sea = Vector2i(int(base[0]), int(base[1]))
    if not check(sea.x >= 0, "The reserve aircraft could not rebase to the carrier"):
        return
    press_key(KEY_R)
    game.center_on_tile(sea.x - width, sea.y)
    await settle()
    await click_at(root.get_visible_rect().get_center(), MOUSE_BUTTON_LEFT)
    game.command("select %d" % carrier_id)
    shell.refresh_unit_hud()
    var onboard: Dictionary = JSON.parse_string(game.unit_interface()).transport
    if not check(onboard.members.size() == 2 and int(onboard.members[1][0]) == reserve,
            "The reserve aircraft did not join the carrier roster"):
        return
    var extension := ".c7py" if OS.has_environment("OPENCIV3_REFERENCE_ROOT") else ".c7native"
    var saved := "user://rebase-test" + extension
    var message: String = game.save_game(saved)
    if not check(message.begins_with("Saved "), message):
        return
    message = game.load_game(saved)
    if not check(message.begins_with("Loaded ") and ("(%3d,%3d)" % [target.x, target.y]) in unit_line(game, "Test Aircraft"),
            "Rebase was lost after reload: " + message):
        return
    game.command("select %d" % carrier_id)
    var restored: Dictionary = JSON.parse_string(game.unit_interface()).transport
    if not check(restored.members.size() == 2 and int(restored.members[1][0]) == reserve,
            "The aircraft carrier lost its cargo after reload"):
        return
    print("SHARED_TRANSPORT_REBASE ", target, " ", second)
    quit()
