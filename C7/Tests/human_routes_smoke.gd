extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func check(value: bool, message: String) -> bool:
    if not value:
        push_error("HUMAN_ROUTES_SMOKE: " + message)
        quit(1)
    return value

func click_at(position: Vector2, button: MouseButton) -> void:
    var motion := InputEventMouseMotion.new()
    motion.position = position
    motion.global_position = position
    Input.parse_input_event(motion)
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = position
        event.global_position = position
        event.button_index = button
        event.pressed = pressed
        Input.parse_input_event(event)
        await process_frame

func press_key(key: Key) -> void:
    var event := InputEventKey.new()
    event.physical_keycode = key
    event.pressed = true
    root.push_input(event)

func run_test() -> void:
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
    fixture.call("enable_unit_animations")
    var probe := Node.new()
    probe.set_script(load("res://Tests/HumanUnitSmoke.py"))
    root.add_child(probe)
    var source: Vector2 = probe.call("prepare_route")
    var game: Node = load("res://PythonGame.tscn").instantiate()
    root.add_child(game)
    current_scene = game
    for frame in range(20):
        await process_frame
        if game.call("awaiting_human"):
            break
    if not check(game.call("awaiting_human"), "No human turn"):
        return
    var map := game.get_node("Map")
    if not check(game.call("selected_unit") >= 0, "No automatic selection at turn start"):
        return
    map.call("center_tile", int(source.x), int(source.y))
    await process_frame
    var point: Vector2 = map.call("tile_screen_position", int(source.x), int(source.y))
    probe.call("fortify_route_unit")
    for attempt in range(50):
        await click_at(point, MOUSE_BUTTON_LEFT)
        if game.call("selected_unit") == probe.call("selected_id") and probe.call("route_unit_awake_at", int(source.x), int(source.y)):
            break
    if not check(game.call("selected_unit") == probe.call("selected_id") and probe.call("route_unit_awake_at", int(source.x), int(source.y)),
            "Clicking the fortified unit did not wake and select it"):
        return
    await process_frame
    var cursor := map.get_node_or_null("SelectionCursors/SelectionCursor") as AnimatedSprite2D
    if not check(cursor != null and cursor.visible and cursor.is_playing()
            and cursor.sprite_frames.get_frame_count("default") == 30
            and cursor.sprite_frames.get_frame_texture("default", 1).get_size() == Vector2(93, 46),
            "The original selection cursor was not playing"):
        return
    var details := game.get_node("HUD/TileInfo") as Control
    game.call("open_tile_info", int(source.x), int(source.y))
    await RenderingServer.frame_post_draw
    if not check(details.visible and map.call("animation_frame", probe.call("selected_id")) < 0,
            "Terrain Info should hide the unit shown behind the frame"):
        return
    details.hide()
    await RenderingServer.frame_post_draw
    if not check(map.call("animation_frame", probe.call("selected_id")) >= 0,
            "Closing Terrain Info should restore the unit sprite"):
        return
    var clear_fog_count: int = map.call("fog_count")
    fixture.call("dim_tile", int(source.x), int(source.y))
    map.call("queue_redraw")
    await RenderingServer.frame_post_draw
    var dim_fog_count: int = map.call("fog_count")
    if not check(dim_fog_count > clear_fog_count, "Losing sight of one tile should add fog"):
        return
    game.call("open_tile_info", int(source.x), int(source.y))
    await RenderingServer.frame_post_draw
    if not check(map.call("fog_count") == clear_fog_count
            and map.call("animation_frame", probe.call("selected_id")) < 0
            and "Outside current sight" in details.get_node("Box/Details/Text").text,
            "Terrain Info should brighten explored terrain while preserving actual sight"):
        return
    details.hide()
    await RenderingServer.frame_post_draw
    if not check(map.call("fog_count") == dim_fog_count, "Closing Terrain Info should restore fog"):
        return
    fixture.call("restore_sight")
    map.call("queue_redraw")
    var destination: Vector2 = probe.call("destination")
    point = map.call("tile_screen_position", int(destination.x), int(destination.y))
    var selection: int = game.call("selected_unit")
    await click_at(point, MOUSE_BUTTON_LEFT)
    if not check(game.call("selected_unit") == selection, "A blank map click cleared unit selection"):
        return
    press_key(KEY_ENTER)
    if not check(game.call("awaiting_human") and not game.get_node("CityRiotWarning").visible,
            "Enter attempted to end the turn with active units"):
        return
    await click_at(point, MOUSE_BUTTON_RIGHT)
    if not check(details.visible and "Food:" in details.get_node("Box/Yields").text
            and probe.call("route_unit_awake_at", int(source.x), int(source.y)),
            "Right-click on empty terrain should inspect it without moving the unit"):
        return
    details.hide()
    await process_frame
    var goto_button := game.get_node("HUD/Units/GoTo") as TextureButton
    if not check(goto_button.visible and goto_button.texture_normal != null, "The original Go To button is missing"):
        return
    await click_at(goto_button.get_global_rect().get_center(), MOUSE_BUTTON_LEFT)
    var status := game.get_node("HUD/Units/UnitStatus") as Label
    if not check("Left-click" in status.text or "left-click" in status.text, "Go To did not start"):
        return
    var motion := InputEventMouseMotion.new()
    motion.position = point
    motion.global_position = point
    root.push_input(motion, true)
    if not check(int(map.call("route_preview_turns")) >= 2 and "Go To estimate" in status.text,
            "Go To did not preview the multi-turn path"):
        return
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-route-preview.png")
    await click_at(point, MOUSE_BUTTON_RIGHT)
    if not check(details.visible and map.call("route_preview_turns") < 0 and probe.call("route_unit_awake_at", int(source.x), int(source.y)),
            "Right-click in Go To should cancel the preview and open Terrain Info"):
        return
    details.hide()
    await process_frame
    var goto := InputEventAction.new()
    goto.action = "unit_goto"
    goto.pressed = true
    root.push_input(goto)
    root.push_input(motion, true)
    press_key(KEY_C)
    if not check(map.call("route_preview_turns") < 0 and "Go To" not in status.text,
            "A different map shortcut did not cancel the Go To preview"):
        return
    point = map.call("tile_screen_position", int(destination.x), int(destination.y))
    Input.parse_input_event(goto)
    await process_frame
    await click_at(point, MOUSE_BUTTON_LEFT)
    if not check(probe.call("record_route"), "Movement destination was not retained"):
        return
    if not check("Go To will continue next turn" in status.text, "Go To did not indicate that the route was queued"):
        return
    var saw_run := false
    var playback_deadline := Time.get_ticks_msec() + 10000
    while game.call("playing_unit_animation") and Time.get_ticks_msec() < playback_deadline:
        saw_run = saw_run or map.call("unit_playback_action", probe.call("selected_id")) == "RUN"
        await process_frame
    if not check(saw_run, "Go To did not play a run clip"):
        return
    if not check(not game.call("playing_unit_animation"), "Go To playback did not finish"):
        return
    game.get_node("HUD/Bar/EndTurn").emit_signal("pressed")
    var riot := game.get_node("CityRiotWarning") as ConfirmationDialog
    if riot.visible:
        riot.get_ok_button().emit_signal("pressed")
    if not check(game.call("selected_unit") == -1, "End Turn retained selection"):
        return
    for frame in range(600):
        await process_frame
        var trade := game.get_node("Trade") as ConfirmationDialog
        if trade.visible:
            trade.hide()
            trade.emit_signal("canceled")
        if not check(not game.call("has_failed"), "Gameplay failed during round"):
            return
        if game.call("turn_number") == 1 and game.call("awaiting_human"):
            if not check(game.call("selected_unit") >= 0, "New human turn did not select a unit"):
                return
            if not check(probe.call("route_resumed"), "Route did not resume next turn"):
                return
            print("HUMAN_ROUTES_SMOKE: PASS — click to wake, guarded Enter, Terrain Info, Go To playback and persistent routes")
            quit(0)
            return
    check(false, "Next human turn missing")
