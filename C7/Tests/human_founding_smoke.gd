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

func check(value: bool, message: String) -> bool:
    if not value:
        push_error("HUMAN_FOUNDING_SMOKE: " + message)
        quit(1)
    return value

func run_test() -> void:
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
    var probe := Node.new()
    probe.set_script(load("res://Tests/HumanUnitSmoke.py"))
    root.add_child(probe)
    var position: Vector2 = probe.call("prepare_settler")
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
    await click_at(screen)
    var button := game.get_node("HUD/Units/FoundCity") as Button
    if not check(button.visible and not button.disabled, "Found City unavailable"):
        return
    await click_at(button.get_global_rect().get_center())
    var dialog := game.get_node("FoundCity") as ConfirmationDialog
    if not check(dialog.visible, "Naming dialog did not open"):
        return
    var name := dialog.get_node("Contents/Name") as LineEdit
    if not check(not name.text.is_empty(), "No suggested city name"):
        return
    dialog.hide()
    dialog.emit_signal("canceled")
    if not check(game.call("selected_unit") == probe.call("selected_id"), "Cancel lost settler selection"):
        return
    await click_at(button.get_global_rect().get_center())
    name.text = "   "
    dialog.emit_signal("confirmed")
    if not check(dialog.visible and not dialog.get_node("Contents/Error").text.is_empty(), "Blank name was not rejected"):
        return
    name.text = "Python Settlement"
    dialog.emit_signal("confirmed")
    await process_frame
    if not check(probe.call("founded", "Python Settlement"), "City was not founded or state invalid"):
        return
    if not check(not dialog.visible and game.call("selected_unit") >= 0 and game.call("selected_unit") != probe.call("selected_id"), "Founding did not select another unit"):
        return
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-founded-city.png")
    print("HUMAN_FOUNDING_SMOKE: PASS — dialog, cancellation, blank-name validation, founding, and state validation")
    quit(0)
