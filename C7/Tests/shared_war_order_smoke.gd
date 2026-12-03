extends SceneTree

const TARGET := Vector2i(56, 52)


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func button_named(panel: Node, caption: String) -> Button:
    for button in panel.find_children("*", "Button", true, false):
        if button.text == caption:
            return button
    return null


func relation(game: Node) -> String:
    var report: Dictionary = JSON.parse_string(game.advisor_interface("foreign", "treaties"))
    for row in report.rows:
        if row[0] == "China":
            return row[1]
    return ""


func select_unit(shell: Node, name: String) -> bool:
    for line in shell.game.command("units").split("\n"):
        var entry: String = line.strip_edges().trim_prefix("*").strip_edges()
        if entry.get_slice(" ", 0).is_valid_int() and name in entry:
            shell.game.command("select " + entry.get_slice(" ", 0))
            shell.refresh_unit_hud()
            return true
    return false


func click_target(map: Node, tile := TARGET) -> void:
    var point: Vector2 = map.tile_screen_position(tile.x, tile.y)
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = point
        event.button_index = MOUSE_BUTTON_LEFT
        event.pressed = pressed
        root.push_input(event)
    await process_frame
    await process_frame


func check_cursor(map: Node, point: Vector2, expected: String) -> bool:
    root.warp_mouse(point)
    var deadline := Time.get_ticks_msec() + 2000
    await process_frame
    while map.bombard_cursor_state() != expected and Time.get_ticks_msec() < deadline:
        await process_frame
    return check(map.bombard_cursor_state() == expected,
            "Expected bombardment cursor '%s' at %s, got '%s'" % [expected, point, map.bombard_cursor_state()])


func check_warning(shell: Node, caption: String) -> bool:
    var panel: Control = shell.native_interface
    var warning := panel.find_child("WarOrderWarning", true, false) as Label
    return check(panel.visible and warning != null and "China" in warning.text
            and button_named(panel, caption) != null and button_named(panel, "Cancel") != null
            and panel.popup_art != null and relation(shell.game) == "At peace",
            "%s did not open the Foreign Advisor while at peace. Visible %s, warning %s, relationship %s, status %s"
            % [caption, panel.visible, warning.text if warning != null else "", relation(shell.game),
                shell.game.native_status()])


func defenders(game: Node) -> Array:
    var tile: Dictionary = JSON.parse_string(game.map_context_data(TARGET.x, TARGET.y))
    return tile.get("foreign_units", [])


func checkpoint_war(shell: Node) -> bool:
    var extension := ".c7py" if OS.has_environment("OPENCIV3_REFERENCE_ROOT") else ".c7native"
    var saved := "user://war-order-%d%s" % [OS.get_process_id(), extension]
    var before: String = shell.game.command("units")
    var target_before := defenders(shell.game)
    var output: String = shell.game.save_game(saved)
    if not check(output.begins_with("Saved "), output):
        return false
    var error: String = shell.open_campaign(saved)
    DirAccess.remove_absolute(ProjectSettings.globalize_path(saved))
    return check(error.is_empty() and relation(shell.game) == "At war" and shell.game.command("units") == before
            and defenders(shell.game) == target_before,
            "The confirmed war order did not round-trip: " + error)


func run() -> void:
    root.size = Vector2i(880, 620)
    var windowed := DisplayServer.get_name() != "headless"
    var path := OS.get_environment("OPENCIV3_TEST_WAR_ORDER")
    if not check(FileAccess.file_exists(path), "Set OPENCIV3_TEST_WAR_ORDER to the war order fixture"):
        return
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    var game: Node = shell.game
    var map: Node = game.get_node("Map")
    var panel: Control = shell.native_interface
    var error: String = shell.open_campaign(path)
    if not check(error.is_empty() and select_unit(shell, "Catapult"), "Could not load and select the Catapult: " + error):
        return
    game.center_on_tile(54, 52)
    await process_frame
    await process_frame
    var start: String = game.campaign_status()
    if not check(select_unit(shell, "Worker"), "Could not select the Worker"):
        return
    var worker_step := InputEventKey.new()
    worker_step.physical_keycode = KEY_RIGHT
    worker_step.pressed = true
    root.push_input(worker_step)
    await create_timer(0.12).timeout
    if not check(shell.hud_status.text == "Non-combat units cannot attack." and relation(game) == "At peace",
            "The blocked Worker order did not explain why it could not attack"):
        return
    if not check(select_unit(shell, "Catapult"), "Could not reselect the Catapult"):
        return
    var units: String = game.command("units")
    var original_defenders := defenders(game)
    if not check(original_defenders.size() == 1, "The fixture should have one defender"):
        return
    shell.unit_buttons.bombard.pressed.emit()
    var blocked := Vector2i(58, 52)
    if DisplayServer.get_name() != "headless":
        var allowed_point: Vector2 = map.tile_screen_position(TARGET.x, TARGET.y)
        var blocked_point: Vector2 = map.tile_screen_position(blocked.x, blocked.y)
        if not await check_cursor(map, allowed_point, "allowed"):
            return
        if not await check_cursor(map, blocked_point, "denied"):
            return
        if not await check_cursor(map, shell.next_turn_button.get_global_rect().get_center(), ""):
            return
        if not await check_cursor(map, allowed_point, "allowed"):
            return
    await click_target(map, blocked)
    if not check(map.bombard_active() and not panel.visible and relation(game) == "At peace"
            and game.command("units") == units and defenders(game) == original_defenders,
            "A blocked tile changed the campaign or left targeting mode"):
        return
    await create_timer(0.12).timeout
    if not check(shell.hud_status.text == "This unit cannot bombard that tile",
            "The invalid target did not show a bombardment notice"):
        return
    await click_target(map)
    if not check(not map.bombard_active() and map.bombard_cursor_state().is_empty(),
            "Opening the Foreign Advisor left the custom map cursor active"):
        return
    if not check_warning(shell, "Declare War and Bombard"):
        return
    shell.end_turn()
    button_named(panel, "Cancel").pressed.emit()
    if not check(not panel.visible and relation(game) == "At peace"
            and game.campaign_status() == start and game.command("units") == units
            and defenders(game) == original_defenders,
            "Cancel changed diplomacy, the turn, or unit movement"):
        return

    shell.unit_buttons.bombard.pressed.emit()
    await click_target(map)
    if not check_warning(shell, "Declare War and Bombard") or not check(select_unit(shell, "Archer"), "Could not switch units"):
        return
    button_named(panel, "Declare War and Bombard").pressed.emit()
    if not check(shell.file_error.visible and relation(game) == "At peace",
            "A stale bombardment confirmation changed diplomacy"):
        return
    shell.file_error.hide()

    if not check(select_unit(shell, "Catapult"), "Could not reselect the Catapult"):
        return
    shell.unit_buttons.bombard.pressed.emit()
    await click_target(map)
    if not check_warning(shell, "Declare War and Bombard"):
        return
    button_named(panel, "Declare War and Bombard").pressed.emit()
    var wounded := defenders(game)
    if not check(relation(game) == "At war" and (not windowed or map.movement_playing())
            and game.command("units") != units and wounded.size() == 1
            and int(wounded[0].hp) == int(original_defenders[0].hp) - 1,
            "Confirm did not declare war and fire the Catapult. Diplomacy %s, animation %s, status %s"
            % [relation(game), map.movement_playing(), shell.status.text]):
        return
    var hit := "Warrior took 1 damage"
    if windowed:
        await process_frame
        if not check(map.movement_playing() and shell.hud_status.text != hit,
                "The bombardment result appeared before its animation finished"):
            return
    map.finish_movement()
    await create_timer(0.12).timeout
    var notices := get_nodes_in_group("campaign_map_notices").filter(func(notice): return notice.visible)
    if not check(shell.hud_status.text == hit and notices.size() == 1 and notices[0].text == hit,
            "The bombardment result was missing or overlapped an earlier map notice"):
        return
    var hit_capture := OS.get_environment("OPENCIV3_MAP_ORDER_CAPTURE")
    if not hit_capture.is_empty() and windowed:
        await RenderingServer.frame_post_draw
        if not check(root.get_texture().get_image().save_png(hit_capture) == OK, "Could not capture the bombardment notice"):
            return
    if not checkpoint_war(shell):
        return

    error = shell.open_campaign(path)
    if not check(error.is_empty() and select_unit(shell, "Archer"), "Could not load and select the Archer: " + error):
        return
    shell.unit_buttons.goto.pressed.emit()
    await click_target(map)
    if not check_warning(shell, "Declare War and Move"):
        return
    button_named(panel, "Cancel").pressed.emit()
    var east := InputEventKey.new()
    east.physical_keycode = KEY_RIGHT
    east.pressed = true
    root.push_input(east)
    await process_frame
    await process_frame
    if not check_warning(shell, "Declare War and Move"):
        return
    var capture := OS.get_environment("OPENCIV3_WAR_ORDER_CAPTURE")
    if not capture.is_empty() and windowed:
        await RenderingServer.frame_post_draw
        var frame := panel.find_child("Frame", true, false) as Control
        var portrait := panel.find_child("PopupAdvisorPortrait", true, false) as TextureRect
        if not check(frame != null and root.get_visible_rect().encloses(frame.get_global_rect())
                and portrait != null and portrait.texture != null
                and root.get_texture().get_image().save_png(capture) == OK,
                "The Foreign Advisor confirmation did not fit or lost its portrait"):
            return
    button_named(panel, "Declare War and Move").pressed.emit()
    if not check(relation(game) == "At war" and map.melee_round() == 1,
            "Confirm did not declare war and start melee combat"):
        return
    map.finish_movement()
    if not checkpoint_war(shell):
        return
    print("SHARED_WAR_ORDER PASS")
    quit()
