extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func run_test() -> void:
    assert(not ClassDB.class_exists("CSharpScript"))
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
    var ready := false
    for step in range(1500):
        await create_timer(0.05).timeout
        if current_scene.name == "QuickStart" and current_scene.get_node("Error").visible:
            push_error(current_scene.get_node("Error").dialog_text)
            quit(1)
            return
        if current_scene.scene_file_path == "res://PythonGame.tscn" and current_scene.call("awaiting_human"):
            ready = true
            break
    assert(ready, "Quick Start did not enter gameplay")
    await RenderingServer.frame_post_draw
    assert(current_scene.get_node("Map").call("unit_count") > 0)
    root.get_texture().get_image().save_png("res://../.tools/python-quick-start.png")
    var saves := Node.new()
    saves.set_script(load("res://Tests/SaveGameSmoke.py"))
    root.add_child(saves)
    assert(saves.call("check_autosave", 0))
    print("QUICK_START_SMOKE: PASS — main-menu button, recoverable error, generated gameplay, rendered units and initial autosave")
    current_scene.queue_free()
    setup.queue_free()
    saves.queue_free()
    fixture.queue_free()
    await process_frame
    quit(0)
