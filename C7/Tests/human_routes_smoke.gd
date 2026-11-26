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

func run_test() -> void:
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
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
    for attempt in range(50):
        await click_at(point, MOUSE_BUTTON_LEFT)
        if game.call("selected_unit") == probe.call("selected_id"):
            break
    if not check(game.call("selected_unit") == probe.call("selected_id"), "Mouse selection failed"):
        return
    var destination: Vector2 = probe.call("destination")
    point = map.call("tile_screen_position", int(destination.x), int(destination.y))
    await click_at(point, MOUSE_BUTTON_RIGHT)
    if not check(probe.call("record_route"), "Movement destination was not retained"):
        return
    game.get_node("HUD/Bar/EndTurn").emit_signal("pressed")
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
            print("HUMAN_ROUTES_SMOKE: PASS — mouse movement order resumed after a full scenario round")
            quit(0)
            return
    check(false, "Next human turn missing")
