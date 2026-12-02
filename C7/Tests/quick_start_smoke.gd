extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func run_test() -> void:
    assert(not ClassDB.class_exists("CSharpScript"))
    var assertions := Node.new()
    assertions.set_script(load("res://Tests/ScenarioAssertions.py"))
    root.add_child(assertions)
    assert(assertions.call("configure_classic_media"))
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
    var setup := Node.new()
    setup.set_script(load("res://Tests/NewGameSmoke.py"))
    root.add_child(setup)
    setup.call("configure_quick_start", true)
    change_scene_to_file("res://UIElements/MainMenu/main_menu.tscn")
    await process_frame
    await process_frame
    current_scene.get_node("%MainMenuContainer/QuickStart").emit_signal("pressed")
    for step in range(200):
        await create_timer(0.02).timeout
        if current_scene.name == "QuickStart" and current_scene.get_node("Error").visible:
            break
    assert(current_scene.name == "QuickStart")
    assert(current_scene.get_node("Error").visible)
    assert("conquests.biq" in current_scene.get_node("Error").dialog_text)
    current_scene.get_node("Error").emit_signal("confirmed")
    await process_frame
    await process_frame
    assert(current_scene.name == "MainMenu")
    setup.call("configure_quick_start", false)
    current_scene.get_node("%MainMenuContainer/QuickStart").emit_signal("pressed")
    var dawn: AcceptDialog
    for step in range(1500):
        await create_timer(0.05).timeout
        if current_scene.name == "QuickStart" and current_scene.get_node("Error").visible:
            push_error(current_scene.get_node("Error").dialog_text)
            quit(1)
            return
        if current_scene.scene_file_path == "res://PythonGame.tscn":
            dawn = current_scene.get_node("DawnOfCivilization")
            if dawn.visible:
                break
    assert(dawn != null and dawn.visible, "Quick Start did not show Dawn of Civilization")
    assert(dawn.get_node("Contents/Background").texture != null)
    var acknowledge := dawn.get_node("Contents/Acknowledge") as TextureButton
    assert(acknowledge.texture_normal != null)
    assert(setup.call("check_dawn_message", dawn.get_node("Contents/Message").text))
    for frame in range(4):
        await process_frame
    assert(not current_scene.call("awaiting_human"))
    assert(current_scene.get_node("HUD/Bar/EndTurn").disabled)
    assert(not root.get_node("GlobalAudioManager/MusicPlayer").playing)
    await RenderingServer.frame_post_draw
    assert(current_scene.get_node("Map").call("unit_sprite_count") > 0)
    root.get_texture().get_image().save_png("res://../.tools/python-dawn-of-civilization.png")
    for pressed in [true, false]:
        var confirm := InputEventKey.new()
        confirm.keycode = KEY_ENTER
        confirm.pressed = pressed
        dawn.push_input(confirm)
        await process_frame
    for step in range(100):
        await process_frame
        if current_scene.call("awaiting_human"):
            break
    assert(not dawn.visible and current_scene.call("awaiting_human"), "Acknowledging Dawn did not start the first turn")
    await RenderingServer.frame_post_draw
    assert(current_scene.get_node("Map").call("unit_sprite_count") > 0)
    root.get_texture().get_image().save_png("res://../.tools/python-quick-start.png")
    var saves := Node.new()
    saves.set_script(load("res://Tests/SaveGameSmoke.py"))
    root.add_child(saves)
    assert(saves.call("check_autosave", 0))
    print("QUICK_START_SMOKE: PASS — main menu, recoverable error, Dawn acknowledgement, rendered units and initial autosave")
    current_scene.queue_free()
    setup.queue_free()
    saves.queue_free()
    fixture.queue_free()
    await process_frame
    quit(0)
