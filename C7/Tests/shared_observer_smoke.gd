extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func click_caption(panel: Node, caption: String) -> bool:
    for button in panel.find_children("*", "Button", true, false):
        if button.text == caption and not button.disabled:
            button.pressed.emit()
            return true
    return false


func observer_shortcut(key: Key) -> void:
    var event := InputEventKey.new()
    event.physical_keycode = key
    event.pressed = true
    event.ctrl_pressed = true
    event.alt_pressed = true
    event.shift_pressed = true
    root.push_input(event)


func double_click_tile(point: Vector2) -> void:
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = point
        event.global_position = point
        event.button_index = MOUSE_BUTTON_LEFT
        event.double_click = pressed
        event.pressed = pressed
        root.push_input(event, true)
        await process_frame
        await process_frame
    await process_frame


func run() -> void:
    root.size = Vector2i(850, 580)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    shell.start_new_campaign("Rome", "Chieftain")
    await process_frame
    var game: Node = shell.game
    var map: Node = game.get_node("Map")
    var panel: Node = shell.native_interface
    shell.set_preference("game", "prompt_for_research", false)
    var capital: Dictionary = JSON.parse_string(game.city_interface(0))
    var capital_tile := Vector2i(int(capital.x), int(capital.y))
    game.center_on_tile(capital_tile.x, capital_tile.y)
    await double_click_tile(map.tile_screen_position(capital_tile.x, capital_tile.y))
    if not check(panel.visible and panel.find_child("CityMap", true, false) != null,
            "Double-clicking the capital during manual play did not open the city screen"):
        return
    panel.close_city()
    var far_tile := Vector2i(30, 4)
    if not check(game.map_context_data(far_tile.x, far_tile.y) == "{}", "The fixture revealed the remote tile before Observer Mode"):
        return
    shell.set_map_grid(true)
    game.center_on_tile(far_tile.x, far_tile.y)
    await process_frame
    var hidden_grid: int = map.grid_tiles_drawn()

    panel.show_game_menu()
    if not check(click_caption(panel, "Observer Mode…"), "The Game Menu does not offer Observer Mode"):
        return
    var count := panel.find_child("ObserverTurns", true, false) as SpinBox
    count.get_line_edit().text = "0"
    if not check(click_caption(panel, "Observe"), "Could not enter Observer Mode"):
        return
    await process_frame
    var state: Dictionary = JSON.parse_string(game.unit_interface())
    var revealed: Dictionary = JSON.parse_string(game.map_context_data(far_tile.x, far_tile.y))
    if not check(state.get("observer", false) and not state.active and int(state.selected) == -1
            and shell.observer_turns_remaining == 0
            and shell.diplomacy_button.disabled and not shell.unit_buttons.found.visible
            and not shell.next_turn_button.disabled
            and not revealed.is_empty() and not revealed.active and map.grid_tiles_drawn() > hidden_grid,
            "The observer view did not reveal the map or lock player orders: " + game.native_status()):
        return
    var rome: Dictionary = JSON.parse_string(game.map_context_data(capital_tile.x, capital_tile.y))
    if not check(rome.city == null and rome.foreign_city.name == "Rome" and rome.contacts.is_empty(),
            "Observer Mode did not expose a read-only city context"):
        return
    var output := OS.get_environment("OPENCIV3_OBSERVER_CAPTURE")
    var terrain_info: Control = shell.map_context.terrain_info
    for tile in [far_tile, capital_tile]:
        game.center_on_tile(tile.x, tile.y)
        await process_frame
        var point: Vector2 = map.tile_screen_position(tile.x, tile.y)
        await double_click_tile(point)
        if not check(terrain_info.visible and shell.map_context.inspected_tile == tile
                and terrain_info.get_node("Box/Yields").visible and not panel.visible,
                "Observer double-click at %s did not inspect %s (inspector visible: %s, inspected: %s, city panel: %s)" %
                [point, tile, terrain_info.visible, shell.map_context.inspected_tile, panel.visible]):
            return
        if tile != far_tile and not output.is_empty() and DisplayServer.get_name() != "headless":
            await RenderingServer.frame_post_draw
            if not check(root.get_texture().get_image().save_png(output.get_basename() + "-terrain.png") == OK,
                    "Could not capture the observer terrain inspector"):
                return
        terrain_info.hide()
        await process_frame
    game.center_on_tile(far_tile.x, far_tile.y)
    shell.set_map_grid(false)
    observer_shortcut(KEY_G)
    await process_frame
    if not check(map.shows_tile_coordinates() and map.grid_tiles_drawn() > hidden_grid,
            "The observer coordinate shortcut did not enable the Rust grid labels"):
        return
    if not output.is_empty() and DisplayServer.get_name() != "headless":
        await RenderingServer.frame_post_draw
        root.get_texture().get_image().save_png(output)
    shell.next_turn_button.pressed.emit()
    state = JSON.parse_string(game.unit_interface())
    if not check(int(state.turn) == 1 and state.observer_ready and "Worker#1: WorkerPlan" in game.command("plans"),
            "Next Turn did not let the AI act for Rome: " + game.native_status()):
        return

    panel.show_game_menu()
    if not check(click_caption(panel, "Fast Forward…"), "Observer Mode cannot start a second run"):
        return
    count = panel.find_child("ObserverTurns", true, false) as SpinBox
    count.get_line_edit().text = "2"
    if not check(click_caption(panel, "Start") and shell.next_turn_button.disabled, "Fast Forward did not suspend manual stepping"):
        return
    shell.end_turn()
    panel.show_game_menu()
    if not check(click_caption(panel, "Pause Fast Forward") and shell.observer_turns_remaining == 0
            and int(JSON.parse_string(game.unit_interface()).turn) == 1,
            "Manual stepping advanced the paused observer run"):
        return
    if not check(click_caption(panel, "Fast Forward…"), "A paused observer run cannot restart"):
        return
    count = panel.find_child("ObserverTurns", true, false) as SpinBox
    count.get_line_edit().text = "2"
    if not check(click_caption(panel, "Start"), "Could not start Fast Forward"):
        return
    var deadline := Time.get_ticks_msec() + 30000
    while shell.observer_turns_remaining > 0 and Time.get_ticks_msec() < deadline:
        await process_frame
    state = JSON.parse_string(game.unit_interface())
    if not check(int(state.turn) == 3 and state.observer_ready and shell.observer_turns_remaining == 0,
            "Fast Forward did not stop after exactly two more turns: " + game.native_status()):
        return

    var extension := ".c7py" if OS.has_environment("OPENCIV3_REFERENCE_ROOT") else ".c7native"
    var saved := "user://observer-smoke" + extension
    var message: String = game.save_game(saved)
    if not check(message.begins_with("Saved "), message):
        return
    panel.show_game_menu()
    if not check(click_caption(panel, "Resume Playing"), "Observer Mode cannot restore manual play"):
        return
    state = JSON.parse_string(game.unit_interface())
    if not check(int(state.turn) == 3 and not state.observer and state.active
            and not shell.diplomacy_button.disabled and shell.unit_buttons.found.visible
            and not map.shows_tile_coordinates()
            and game.map_context_data(far_tile.x, far_tile.y) == "{}",
            "Resuming did not restore the turn and the player's fog: " + game.native_status()):
        return
    message = shell.open_campaign(saved)
    state = JSON.parse_string(game.unit_interface())
    if not check(message.is_empty() and int(state.turn) == 3 and not state.observer and state.active
            and game.map_context_data(far_tile.x, far_tile.y) == "{}",
            "The saved observer campaign did not load into manual play: " + message):
        return
    var victory_save := OS.get_environment("OPENCIV3_TEST_OBSERVER_VICTORY")
    if not victory_save.is_empty():
        message = shell.open_campaign(victory_save)
        if not check(message.is_empty(), message):
            return
        shell.set_observer_mode(true, 5)
        deadline = Time.get_ticks_msec() + 30000
        while shell.observer_turns_remaining > 0 and Time.get_ticks_msec() < deadline:
            await process_frame
        await process_frame
        state = JSON.parse_string(game.unit_interface())
        if not check(int(state.turn) == 1 and not state.observer_ready and not state.victory.is_empty()
                and shell.observer_turns_remaining == 0 and panel.visible,
                "Fast Forward did not stop and present the victory: " + str(state)):
            return
        print("SHARED_OBSERVER_VICTORY PASS")
    print("SHARED_OBSERVER PASS")
    quit()
