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
        if button.text == caption:
            button.pressed.emit()
            return true
    return false


func press_key(key: Key, ctrl := false) -> void:
    var event := InputEventKey.new()
    event.keycode = key
    event.ctrl_pressed = ctrl
    event.pressed = true
    root.push_input(event)


func send_mouse_button(button: MouseButton, point: Vector2, pressed: bool) -> void:
    var event := InputEventMouseButton.new()
    event.button_index = button
    event.position = point
    event.pressed = pressed
    root.push_input(event)


func check_camera(map: Node) -> bool:
    var pointer: Vector2 = map.tile_screen_position(52, 54)
    send_mouse_button(MOUSE_BUTTON_WHEEL_UP, pointer, true)
    if not check(is_equal_approx(map.map_zoom(), 1.1)
            and map.tile_screen_position(52, 54).distance_to(pointer) < 0.01,
            "The scroll wheel did not zoom around the pointer"):
        return false
    send_mouse_button(MOUSE_BUTTON_WHEEL_DOWN, pointer, true)
    if not check(is_equal_approx(map.map_zoom(), 1.0), "Opposite scroll directions did not restore the zoom"):
        return false
    var pinch := InputEventMagnifyGesture.new()
    pinch.position = pointer
    pinch.factor = 1.5
    root.push_input(pinch)
    if not check(is_equal_approx(map.map_zoom(), 1.5)
            and map.tile_screen_position(52, 54).distance_to(pointer) < 0.01,
            "Pinch did not zoom around the gesture position"):
        return false
    var end := pointer + Vector2(57, -38)
    send_mouse_button(MOUSE_BUTTON_LEFT, pointer, true)
    var drag := InputEventMouseMotion.new()
    drag.position = end
    drag.relative = end - pointer
    drag.button_mask = MOUSE_BUTTON_MASK_LEFT
    root.push_input(drag)
    send_mouse_button(MOUSE_BUTTON_LEFT, end, false)
    return check(map.tile_screen_position(52, 54).distance_to(end) < 0.01,
            "The map did not track the drag at a non-default zoom")


func check_camera_edges(game: Node) -> bool:
    var map: Node = game.get_node("Map")
    var state: Dictionary = JSON.parse_string(game.debug_render_inputs()).map
    var world: Array = state.world
    if not check(world[2] and not world[3], "The camera fixture needs horizontal wrapping only"):
        return false
    var original_size := root.size
    map.pan_by(Vector2(100000.0, 100000.0))
    var camera: Array = JSON.parse_string(game.debug_render_inputs()).map.camera
    if not check(is_equal_approx(float(camera[0]), float(state.camera[0]) - 100000.0)
            and is_equal_approx(float(camera[1]), -70.0), "Panning crossed the unwrapped north edge"):
        return false
    map.pan_by(Vector2(0.0, -100000.0))
    camera = JSON.parse_string(game.debug_render_inputs()).map.camera
    var south_limit := (float(world[1]) + 1.0) * 32.0 * float(camera[2]) - float(original_size.y) + 140.0
    if not check(is_equal_approx(float(camera[1]), south_limit), "Panning crossed the unwrapped south edge"):
        return false

    root.size = Vector2i(640, 420)
    await process_frame
    await process_frame
    map.zoom_at(0.1, root.get_visible_rect().get_center())
    map.pan_by(Vector2(0.0, 100000.0))
    var resized: Dictionary = JSON.parse_string(game.debug_render_inputs())
    camera = resized.map.camera
    var top := (float(world[1]) + 1.0) * 32.0 * float(camera[2]) - float(root.size.y)
    if not check(Vector2(camera[3], camera[4]).is_equal_approx(Vector2(root.size))
            and is_equal_approx(float(camera[1]), top), "The resized camera did not keep a zoomed-out map in view"):
        return false
    var minimap: Array = resized.minimap.view
    var world_pixels := Vector2(float(world[0]) * 64.0, float(world[1]) * 32.0) * float(camera[2])
    if not check(Vector2(minimap[2], minimap[3]).is_equal_approx(Vector2(root.size) / world_pixels),
            "The minimap did not track the resized camera"):
        return false
    map.pan_by(Vector2(0.0, -100000.0))
    camera = JSON.parse_string(game.debug_render_inputs()).map.camera
    if not check(is_zero_approx(float(camera[1])), "The zoomed-out map could leave the viewport"):
        return false

    root.size = original_size
    await process_frame
    await process_frame
    map.zoom_at(float(state.camera[2]), root.get_visible_rect().get_center())
    game.center_on_capital()
    return true


func run() -> void:
    root.size = Vector2i(1152, 768)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    shell.start_new_campaign("Rome", "Chieftain")
    await create_timer(0.15).timeout
    var game: Node = shell.game
    var map: Node = game.get_node("Map")
    # Keep both zoom levels within the camera bounds for the anchor check.
    game.center_on_tile(54, 44)
    var panel: Control = shell.native_interface
    panel.show_game_menu()
    if not check(click_caption(panel, "Map Options"), "Game Menu did not expose Map Options"):
        return
    var frame := panel.find_child("Frame", true, false) as Control
    var grid := panel.find_child("ShowGrid", true, false) as CheckButton
    var zoom := panel.find_child("MapZoom", true, false) as Button
    await process_frame
    if not check(frame.get_global_rect().encloses(grid.get_global_rect()), "Grid control escaped its frame"):
        return
    if not check("Map: " in game.map_options_report() and "World seed: " in game.map_options_report()
            and map.grid_tiles_drawn() == 0, "Incorrect initial map details or grid"):
        return
    grid.button_pressed = true
    var resources := panel.find_child("ShowResources", true, false) as CheckButton
    resources.button_pressed = true
    var center := root.get_visible_rect().get_center()
    var point: Vector2 = map.tile_screen_position(52, 54)
    zoom.pressed.emit()
    await process_frame
    await process_frame
    if not check(map.grid_tiles_drawn() > 0 and shell.show_undiscovered_resources
            and is_equal_approx(map.map_zoom(), 0.5)
            and map.tile_screen_position(52, 54).is_equal_approx(center + (point - center) * 0.5),
            "Grid, resource display, or center-preserving zoom did not update"):
        return
    var animations := panel.find_child("AnimateUnits", true, false) as CheckButton
    animations.button_pressed = false
    if not check(click_caption(panel, "Back") and click_caption(panel, "Resume Game"),
            "Map Options did not return to the Game Menu"):
        return
    await process_frame
    press_key(KEY_Z)
    press_key(KEY_G, true)
    await process_frame
    await process_frame
    if not check(is_equal_approx(map.map_zoom(), 1.0) and map.grid_tiles_drawn() == 0,
            "The original zoom and grid shortcuts did not apply"):
        return
    game.center_on_capital()
    if not check_camera(map):
        return
    if not await check_camera_edges(game):
        return
    game.command("select 1")
    var units: String = game.command("units")
    var zoom_before: float = map.map_zoom()
    panel.show_game_menu()
    var capital_before: Vector2 = map.tile_screen_position(54, 52)
    press_key(KEY_H)
    if not check(map.tile_screen_position(54, 52).is_equal_approx(capital_before),
            "The capital shortcut panned the map behind the Game Menu"):
        return
    if not check(click_caption(panel, "Resume Game"), "The Game Menu did not return to the map"):
        return
    await process_frame
    press_key(KEY_H)
    if not check(map.tile_screen_position(54, 52).is_equal_approx(center)
            and is_equal_approx(map.map_zoom(), zoom_before) and game.command("units") == units,
            "H did not center on the capital while preserving zoom and selection"):
        return
    press_key(KEY_CAPSLOCK)
    if not check(shell.animate_units, "Caps Lock did not enable unit animations"):
        return
    press_key(KEY_CAPSLOCK)
    if not check(not shell.animate_units, "Caps Lock did not disable unit animations"):
        return
    game.command("select 1")
    var before: String = game.command("units")
    game.map_clicked(52, 54, 2)
    if not check(game.command("units") != before and not map.movement_playing(),
            "Disabling animations stopped gameplay or left a movement tween"):
        return
    press_key(KEY_G, true)
    reload_current_scene()
    await scene_changed
    shell = current_scene
    if not check(shell.show_map_grid and not shell.animate_units and not shell.show_undiscovered_resources,
            "Persistent and per-campaign map options were applied incorrectly"):
        return
    print("SHARED_MAP_OPTIONS PASS")
    shell.quit_game()
