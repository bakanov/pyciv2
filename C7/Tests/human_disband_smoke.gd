extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func check(value: bool, message: String) -> bool:
    if not value:
        push_error("HUMAN_DISBAND_SMOKE: " + message)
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

func run_test() -> void:
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
    fixture.call("enable_unit_animations")
    var probe := Node.new()
    probe.set_script(load("res://Tests/HumanUnitSmoke.py"))
    root.add_child(probe)
    var source: Vector2 = probe.call("prepare")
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
    for attempt in range(50):
        await click_at(point, MOUSE_BUTTON_LEFT)
        if game.call("selected_unit") == probe.call("selected_id"):
            break
    if not check(game.call("selected_unit") == probe.call("selected_id"), "Mouse selection failed"):
        return
    await click_at(game.get_node("HUD/Units/Disband").get_global_rect().get_center(), MOUSE_BUTTON_LEFT)
    var dialog := game.get_node("Disband") as ConfirmationDialog
    if not check(dialog.visible, "Disband confirmation did not open"):
        return
    await RenderingServer.frame_post_draw
    dialog.get_texture().get_image().save_png("res://../.tools/python-disband.png")
    dialog.hide()
    dialog.emit_signal("canceled")
    if not check(not probe.call("unit_removed"), "Cancel removed unit"):
        return
    await click_at(game.get_node("HUD/Units/Disband").get_global_rect().get_center(), MOUSE_BUTTON_LEFT)
    dialog.get_ok_button().emit_signal("pressed")
    var unit_id: int = probe.call("selected_id")
    for frame in range(120):
        if map.call("unit_playback_action", unit_id) == "DEATH" and map.call("animation_frame", unit_id) >= 0:
            break
        await process_frame
    if not check(map.call("unit_playback_action", unit_id) == "DEATH" and not probe.call("unit_removed"),
            "Disband did not show the living unit's death animation before removal"):
        return
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-disband-animation.png")
    var skip := InputEventAction.new()
    skip.action = "toggle_animations"
    skip.pressed = true
    root.push_input(skip, true)
    for frame in range(120):
        if not game.call("playing_unit_animation"):
            break
        await process_frame
    if not check(probe.call("unit_removed"), "Disband did not remove unit"):
        return
    if not check(game.call("selected_unit") >= 0 and game.call("selected_unit") != probe.call("selected_id") and not dialog.visible, "Disband did not select another unit"):
        return
    print("HUMAN_DISBAND_SMOKE: PASS — confirmation, cancellation, death animation, and removal after skipping playback")
    quit(0)
