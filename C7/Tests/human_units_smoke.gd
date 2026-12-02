extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func check(value: bool, message: String) -> bool:
    if not value:
        push_error("HUMAN_UNITS_SMOKE: " + message)
        quit(1)
    return value

func click_at(position: Vector2, button: MouseButton, double_click := false) -> void:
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
        event.double_click = double_click and pressed
        Input.parse_input_event(event)
        await process_frame

func press_action(action: String) -> void:
    var binding := InputMap.action_get_events(action)[0] as InputEventKey
    for pressed in [true, false]:
        var event := binding.duplicate() as InputEventKey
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
    for order in ["Fortify", "Wake"]:
        var button: BaseButton = game.get_node("HUD/Units/" + order)
        await click_at(button.get_global_rect().get_center(), MOUSE_BUTTON_LEFT)
        if not check(probe.call("check_state", "fortified" if order == "Fortify" else "awake"), order + " failed"):
            return
        if order == "Fortify":
            if not check(game.call("selected_unit") != probe.call("selected_id"), "Fortify did not advance selection"):
                return
            map.call("center_tile", int(source.x), int(source.y))
            await process_frame
            point = map.call("tile_screen_position", int(source.x), int(source.y))
            for attempt in range(50):
                await click_at(point, MOUSE_BUTTON_LEFT)
                if game.call("selected_unit") == probe.call("selected_id"):
                    break
            if not check(game.call("selected_unit") == probe.call("selected_id"), "Could not reselect fortified unit"):
                return
            await RenderingServer.frame_post_draw
    var destination: Vector2 = probe.call("destination")
    point = map.call("tile_screen_position", int(destination.x), int(destination.y))
    if not check(map.call("preview_route", point.x, point.y) > 0, "Go To preview is empty"):
        return
    if not check(map.call("route_preview_turns") == 1, "Go To preview should estimate one turn for the next tile"):
        return
    map.call("clear_route_preview")
    var actions := {
        Vector2(0, -2): "north", Vector2(1, -1): "northeast", Vector2(2, 0): "east",
        Vector2(1, 1): "southeast", Vector2(0, 2): "south", Vector2(-1, 1): "southwest",
        Vector2(-2, 0): "west", Vector2(-1, -1): "northwest",
    }
    await press_action("move_unit_" + actions[destination - source])
    if not check(probe.call("check_state", "moved"), "Direction key did not move unit"):
        return
    var playback_deadline := Time.get_ticks_msec() + 10000
    while game.call("playing_unit_animation") and Time.get_ticks_msec() < playback_deadline:
        await process_frame
    if not check(not game.call("playing_unit_animation"), "Direction key movement did not finish playing"):
        return
    map.call("center_tile", int(destination.x), int(destination.y))
    await process_frame
    point = map.call("tile_screen_position", int(destination.x), int(destination.y))
    for attempt in range(50):
        if game.call("selected_unit") == probe.call("selected_id"):
            break
        await click_at(point, MOUSE_BUTTON_LEFT)
    await click_at(game.get_node("HUD/Units/Skip").get_global_rect().get_center(), MOUSE_BUTTON_LEFT)
    if not check(probe.call("check_state", "skipped"), "Skip did not exhaust movement"):
        return
    if not check(game.call("selected_unit") >= 0 and game.call("selected_unit") != probe.call("selected_id"), "Skip did not advance selection"):
        return
    var idle_id: int = game.call("selected_unit")
    map.call("center_tile", int(destination.x), int(destination.y))
    await process_frame
    point = map.call("tile_screen_position", int(destination.x), int(destination.y))
    await click_at(point, MOUSE_BUTTON_LEFT, true)
    if not check(not game.get_node("City").visible, "Double-clicking a unit outside a city opened the city screen"):
        return
    if not check(game.call("selected_unit") == idle_id, "A unit that already moved took selection"):
        return
    var notice := game.get_node_or_null("HUD/MapNotice") as Label
    if not check(notice != null and notice.text == "This unit has already moved.", "Missing exhausted unit notice on the map"):
        return
    await click_at(game.get_node("HUD/Units/Next").get_global_rect().get_center(), MOUSE_BUTTON_LEFT)
    var next_id: int = game.call("selected_unit")
    if not check(next_id >= 0 and next_id != probe.call("selected_id"), "Next Unit did not find an idle unit"):
        return
    await click_at(game.get_node("HUD/Units/Wait").get_global_rect().get_center(), MOUSE_BUTTON_LEFT)
    if not check(game.call("selected_unit") >= 0 and game.call("selected_unit") != next_id, "Wait did not defer the selected unit"):
        return
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-unit-controls.png")
    var end_turn := game.get_node("HUD/Bar/EndTurn") as BaseButton
    await click_at(end_turn.get_global_rect().get_center(), MOUSE_BUTTON_LEFT)
    var riot := game.get_node("CityRiotWarning") as ConfirmationDialog
    if riot.visible:
        riot.get_ok_button().emit_signal("pressed")
    if not check(game.get_node("HUD/Units/Skip").disabled, "Orders still enabled after End Turn"):
        return
    if not check(game.get_node("HUD/Units/Next").disabled and game.get_node("HUD/Units/Wait").disabled, "Selection still enabled after End Turn"):
        return
    source = probe.call("prepare_naval_preview")
    destination = probe.call("destination")
    map.call("select_unit", probe.call("selected_id"))
    map.call("center_tile", int(source.x), int(source.y))
    point = map.call("tile_screen_position", int(destination.x), int(destination.y))
    if not check(map.call("preview_route", point.x, point.y) == 1, "Expected a one-step naval route"):
        return
    if not check(map.call("route_preview_shipwreck_risk"), "Expected a warning for known ocean"):
        return
    await RenderingServer.frame_post_draw
    probe.call("hide_naval_destination")
    map.call("clear_route_preview")
    if not check(map.call("preview_route", point.x, point.y) == 1 and not map.call("route_preview_shipwreck_risk"),
            "Unexplored ocean revealed the shipwreck warning"):
        return
    print("HUMAN_UNITS_SMOKE: PASS — unit controls, turn gating, and fog-aware shipwreck preview")
    quit(0)
