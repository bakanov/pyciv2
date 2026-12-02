extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func observer_key() -> void:
    var event := InputEventKey.new()
    event.physical_keycode = KEY_O
    event.ctrl_pressed = true
    event.alt_pressed = true
    event.shift_pressed = true
    event.pressed = true
    root.push_input(event)

func run_test() -> void:
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
    fixture.call("enable_unit_animations")
    var city: Vector2 = fixture.call("stage_unexplored_port")
    change_scene_to_file("res://PythonGame.tscn")
    for frame in range(90):
        await process_frame
        if current_scene != null and current_scene.call("awaiting_human"):
            break
    var game := current_scene
    assert(game.call("awaiting_human"))
    var map := game.get_node("Map")
    var menu := game.get_node("GameMenu") as AcceptDialog
    var menu_observer := menu.get_node("Contents/Observer") as Button
    var dialog := game.get_node("Observer") as ConfirmationDialog
    var turns := dialog.get_node("Contents/Turns") as SpinBox
    var end_turn := game.get_node("HUD/Bar/EndTurn") as Button
    var status := game.get_node("HUD/StatusPanel/Status") as Label
    var initial_turn: int = game.call("turn_number")
    var known: int = fixture.call("explored_tiles")
    map.call("center_tile", int(city.x), int(city.y))
    await RenderingServer.frame_post_draw
    assert(map.call("fog_count") > 0)
    var city_count: int = map.call("city_count")
    var map_options: String = map.call("map_options")

    game.get_node("HUD/Bar/Menu").emit_signal("pressed")
    assert(menu.visible)
    menu_observer.emit_signal("pressed")
    assert(dialog.visible and not menu.visible and turns.value == 100)
    turns.get_line_edit().text = "0"
    dialog.get_ok_button().emit_signal("pressed")
    await RenderingServer.frame_post_draw
    assert(not dialog.visible and end_turn.text == "Next Turn" and "Observer Mode" in status.text)
    assert(game.call("selected_unit") == -1 and game.get_node("HUD/Bar/Diplomacy").disabled)
    assert(map.call("fog_count") == 0 and map.call("city_count") > city_count)
    assert(fixture.call("explored_tiles") == known)

    var target: Vector2 = map.call("tile_screen_position", int(city.x), int(city.y))
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.button_index = MOUSE_BUTTON_RIGHT
        event.position = target
        event.global_position = target
        event.pressed = pressed
        root.push_input(event)
        await process_frame
    var stack := game.get_node("MapContext") as PopupMenu
    assert(stack.visible and stack.get_item_text(0) == "Terrain Info")
    var galley_index := -1
    var worker_index := -1
    var spearman_found := false
    for i in range(1, stack.item_count):
        if stack.is_item_separator(i):
            continue
        assert(stack.is_item_disabled(i))
        var unit: String = stack.get_item_text(i)
        assert("Scythia" in unit and "/" in unit)
        if "Galley" in unit:
            galley_index = i
        elif "Worker" in unit:
            worker_index = i
            assert(unit.begins_with("    "))
        elif "Spearman" in unit:
            spearman_found = true
    assert(spearman_found and galley_index > 0 and worker_index == galley_index + 1)
    stack.hide()
    stack.id_pressed.emit(0)
    var details := game.get_node("HUD/TileInfo") as Control
    assert(details.visible and "Food:" in details.get_node("Box/Yields").text)
    assert("(" in details.get_node("Box/Details/Text").text)
    details.hide()
    game.call("save_game", fixture.call("observer_save_path"))
    assert(fixture.call("check_observer_save"))

    observer_key()
    assert(game.call("turn_number") == initial_turn and end_turn.text == "End Turn")
    assert(game.call("selected_unit") >= 0 and map.call("map_options") == map_options)
    map.call("center_tile", int(city.x), int(city.y))
    await RenderingServer.frame_post_draw
    assert(map.call("fog_count") > 0 and map.call("city_count") == city_count)

    observer_key()
    assert(dialog.visible)
    turns.get_line_edit().text = "1"
    dialog.get_ok_button().emit_signal("pressed")
    for frame in range(180):
        await process_frame
        if game.call("has_failed"):
            push_error(game.get_node("Notice").dialog_text)
            quit(1)
            return
        if game.call("turn_number") > initial_turn and game.call("awaiting_human"):
            break
        var notice := game.get_node("MilitaryNotice") as AcceptDialog
        if notice.visible:
            notice.get_node("Contents/Acknowledge").emit_signal("pressed")
    assert(game.call("awaiting_human") and game.call("turn_number") == initial_turn + 1)
    for frame in range(8):
        await process_frame
    assert(game.call("awaiting_human") and game.call("turn_number") == initial_turn + 1)
    assert(end_turn.text == "Next Turn" and map.call("fog_count") == 0)

    observer_key()
    fixture.call("prepare_time_limit")
    observer_key()
    assert(dialog.visible)
    turns.get_line_edit().text = "5"
    dialog.get_ok_button().emit_signal("pressed")
    var victory := game.get_node("VictoryNotice") as AcceptDialog
    var notice := game.get_node("MilitaryNotice") as AcceptDialog
    for frame in range(120):
        await process_frame
        if notice.visible:
            notice.get_node("Contents/Acknowledge").emit_signal("pressed")
        if victory.visible:
            break
    assert(victory.visible and game.call("turn_number") == initial_turn + 2)
    victory.get_node("Contents/Continue").emit_signal("pressed")
    for frame in range(90):
        await process_frame
        if game.call("awaiting_human"):
            break
    for frame in range(8):
        await process_frame
    assert(game.call("awaiting_human") and game.call("turn_number") == initial_turn + 2)
    assert(end_turn.text == "Next Turn")
    print("OBSERVER_SMOKE: PASS — original Rise of Rome assets, unit and cargo inspection, map reveal, save isolation, manual resume, bounded autoplay and victory pause")
    game.queue_free()
    fixture.queue_free()
    await process_frame
    quit(0)
