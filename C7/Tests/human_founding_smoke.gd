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
    fixture.call("enable_unit_animations")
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
    var button := game.get_node("HUD/Units/FoundCity") as TextureButton
    if not check(button.visible and not button.disabled and button.texture_normal != null, "Found City unavailable"):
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
    var settler_id: int = probe.call("selected_id")
    var city := game.get_node("City") as Window
    for frame in range(120):
        if map.call("unit_playback_action", settler_id) == "BUILD" and map.call("animation_frame", settler_id) >= 0:
            break
        await process_frame
    if not check(map.call("unit_playback_action", settler_id) == "BUILD" and map.call("animation_frame", settler_id) >= 0,
            "The settler did not draw its build animation"):
        return
    if not check(not probe.call("unit_removed") and not probe.call("founded", "Python Settlement") and not city.visible,
            "Founding completed during the build animation"):
        return
    game.get_node("HUD/Bar/EndTurn").emit_signal("pressed")
    if not check(game.call("awaiting_human"), "End Turn bypassed the founding animation"):
        return
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-founding-build.png")
    for frame in range(230):
        if not game.call("playing_unit_animation"):
            break
        await process_frame
    if not check(probe.call("founded", "Python Settlement"), "City was not founded or state invalid"):
        return
    if not check(not dialog.visible and game.call("selected_unit") >= 0 and game.call("selected_unit") != probe.call("selected_id"), "Founding did not select another unit"):
        return
    var production := city.get_node("Contents/Production") as TextureButton
    if not check(city.visible and city.title == "Python Settlement" and production.texture_normal != null,
            "Founding did not open the new city's production control"):
        return
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-founded-city.png")
    production.pressed.emit()
    var picker := city.get_node("Contents/ProductionPicker")
    var choices := picker.get_node("Choices") as Tree
    if not check(picker.visible and choices.get_root() != null and choices.get_root().get_child_count() > 0,
            "The new city's production picker had no choices"):
        return
    print("HUMAN_FOUNDING_SMOKE: PASS — naming, settler build animation, and city screen after founding")
    quit(0)
