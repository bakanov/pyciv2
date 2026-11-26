extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func click_at(position: Vector2) -> void:
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = position
        event.global_position = position
        event.button_index = MOUSE_BUTTON_LEFT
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
    var position: Vector2 = probe.call("prepare_worker")
    var game: Node = load("res://PythonGame.tscn").instantiate()
    root.add_child(game)
    current_scene = game
    for frame in range(20):
        await process_frame
        if game.call("awaiting_human"):
            break
    var map := game.get_node("Map")
    map.call("center_tile", int(position.x), int(position.y))
    await process_frame
    var screen: Vector2 = map.call("tile_screen_position", int(position.x), int(position.y))
    for attempt in range(50):
        await click_at(screen)
        if game.call("selected_unit") == probe.call("selected_id"):
            break
    var jobs := game.get_node("HUD/Units/Jobs") as OptionButton
    if not jobs.visible or jobs.item_count == 0:
        push_error("HUMAN_WORKER_SMOKE: Worker jobs are missing")
        quit(1)
        return
    var job := jobs.get_selected_id()
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-worker-choices.png")
    await click_at(game.get_node("HUD/Units/Work").get_global_rect().get_center())
    if not probe.call("working", job):
        push_error("HUMAN_WORKER_SMOKE: Start Work did not assign the selected job")
        quit(1)
        return
    if game.call("selected_unit") == probe.call("selected_id"):
        push_error("HUMAN_WORKER_SMOKE: Start Work did not advance selection")
        quit(1)
        return
    map.call("center_tile", int(position.x), int(position.y))
    await process_frame
    screen = map.call("tile_screen_position", int(position.x), int(position.y))
    for attempt in range(50):
        await click_at(screen)
        if game.call("selected_unit") == probe.call("selected_id"):
            break
    if jobs.visible or not probe.call("working", job):
        push_error("HUMAN_WORKER_SMOKE: Inspecting the worker changed its job or offered new work")
        quit(1)
        return
    var stop := game.get_node("StopWork") as ConfirmationDialog
    if not stop.visible or not "remaining" in stop.dialog_text:
        push_error("HUMAN_WORKER_SMOKE: Selecting a working unit did not open its confirmation")
        quit(1)
        return
    await RenderingServer.frame_post_draw
    stop.get_texture().get_image().save_png("res://../.tools/python-stop-work.png")
    stop.hide()
    stop.emit_signal("canceled")
    if not probe.call("working", job):
        push_error("HUMAN_WORKER_SMOKE: Canceling the dialog stopped work")
        quit(1)
        return
    var initial_frame: int = map.call("animation_frame", probe.call("selected_id"))
    var changed := false
    for attempt in range(20):
        await create_timer(0.1).timeout
        if map.call("animation_frame", probe.call("selected_id")) != initial_frame:
            changed = true
            break
    if not changed:
        push_error("HUMAN_WORKER_SMOKE: Worker animation did not advance")
        quit(1)
        return
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-worker-active.png")
    await click_at(game.get_node("HUD/Units/Wake").get_global_rect().get_center())
    if not stop.visible or not probe.call("working", job):
        push_error("HUMAN_WORKER_SMOKE: Wake did not request confirmation before stopping work")
        quit(1)
        return
    stop.get_ok_button().emit_signal("pressed")
    await process_frame
    if probe.call("working", job):
        push_error("HUMAN_WORKER_SMOKE: Wake did not cancel the job")
        quit(1)
        return
    print("HUMAN_WORKER_SMOKE: PASS — assignment, automatic selection, stop prompt, cancellation, animated frames, and confirmed stop")
    quit(0)
