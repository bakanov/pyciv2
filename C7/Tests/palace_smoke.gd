extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func run_test() -> void:
    assert(not ClassDB.class_exists("CSharpScript"))
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
    change_scene_to_file("res://PythonGame.tscn")
    await process_frame
    await process_frame
    for frame in range(30):
        await process_frame
        if current_scene.call("awaiting_human"):
            break
    assert(current_scene.call("awaiting_human"))
    var settings := Node.new()
    settings.set_script(load("res://Tests/PalaceSmoke.py"))
    root.add_child(settings)
    settings.call("standalone", true)
    current_scene.get_node("HUD/Bar/Palace").emit_signal("pressed")
    await process_frame
    var error := current_scene.get_node("HUD/PalaceView/LoadError")
    assert(error.visible)
    error.hide()
    settings.call("standalone", false)
    current_scene.get_node("HUD/Bar/Palace").emit_signal("pressed")
    await process_frame
    var palace := current_scene.get_node("HUD/PalaceView")
    assert(palace.visible)
    assert(not palace.get_node("LoadError").visible)
    var layer := palace.get_node("PalaceBG/PalaceBuildings")
    var switches := layer.get_node("SwitchButtonContainer")
    assert(switches.get_child_count() == 5)
    # Dispatch actual GUI events over the first available building's rectangle.
    var motion := InputEventMouseMotion.new()
    motion.position = layer.global_position + Vector2(5, 530)
    motion.global_position = motion.position
    Input.parse_input_event(motion)
    await process_frame
    assert(layer.call("pending_index") == 0)
    for pressed in [true, false]:
        var click := InputEventMouseButton.new()
        click.button_index = MOUSE_BUTTON_LEFT
        click.pressed = pressed
        click.position = motion.position
        click.global_position = motion.position
        Input.parse_input_event(click)
        await process_frame
    assert(layer.call("placed_count") == 1)
    switches.get_node("european").emit_signal("pressed")
    await process_frame
    assert(layer.call("pending_index") == -1)
    assert(layer.call("placed_count") == 1)
    assert(switches.get_node("european").button_pressed)
    assert(not switches.get_node("american").button_pressed)
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-palace.png")
    palace.get_node("PalaceBG/Close").emit_signal("pressed")
    assert(not palace.visible)
    var shortcut := InputEventAction.new()
    shortcut.action = "show_palace_view"
    shortcut.pressed = true
    Input.parse_input_event(shortcut)
    await process_frame
    assert(palace.visible and layer.call("placed_count") == 1)
    print("PALACE_SMOKE: PASS — gameplay, mouse preview and placement, culture switch, close and keyboard reopen")
    current_scene.queue_free()
    settings.queue_free()
    fixture.queue_free()
    await process_frame
    quit(0)
