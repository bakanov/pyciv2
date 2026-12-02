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
    current_scene.get_node("%MainMenuContainer/NewGame").emit_signal("pressed")
    await process_frame
    await process_frame
    assert(current_scene.scene_file_path == "res://UIElements/NewGame/world_setup.tscn")
    assert(current_scene.get_node("LoadError").visible)
    current_scene.get_node("LoadError").emit_signal("confirmed")
    await process_frame
    await process_frame
    setup.call("configure_quick_start", false)
    current_scene.get_node("%MainMenuContainer/NewGame").emit_signal("pressed")
    await process_frame
    await process_frame
    assert(not current_scene.get_node("LoadError").visible)
    var seed_field := current_scene.get_node("Background/SeedInput") as LineEdit
    seed_field.text = "invalid"
    current_scene.get_node("Background/Confirm").emit_signal("pressed")
    await process_frame
    assert(current_scene.scene_file_path == "res://UIElements/NewGame/world_setup.tscn")
    seed_field.text = "42"
    current_scene.get_node("Background/Pangaea60").emit_signal("pressed")
    current_scene.get_node("Background/Normal").emit_signal("pressed")
    current_scene.get_node("Background/Temperate").emit_signal("pressed")
    current_scene.get_node("Background/Billion4").emit_signal("pressed")
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-world-setup.png")
    current_scene.get_node("Background/Confirm").emit_signal("pressed")
    await process_frame
    await process_frame
    assert(current_scene.has_node("Background/OpponentListScroller"))
    assert(not current_scene.get_node("LoadError").visible)
    current_scene.get_node("Background/OpponentActions/None").emit_signal("pressed")
    var opponents := current_scene.get_node("Background/OpponentListScroller/OpponentListContainer")
    assert(opponents.call("selection", 0) == "NONE")
    current_scene.get_node("Background/OpponentActions/Random").emit_signal("pressed")
    assert(opponents.call("selection", 0) == "Random")
    current_scene.get_node("Background/OpponentActions/None").emit_signal("pressed")
    var rules := current_scene.get_node("Background/RulesContainer")
    rules.get_node("Conquest").button_pressed = false
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-player-setup.png")
    current_scene.get_node("Background/Confirm").emit_signal("pressed")
    var dawn: AcceptDialog
    for step in range(1500):
        await create_timer(0.05).timeout
        if current_scene.has_node("LoadError") and current_scene.get_node("LoadError").visible:
            push_error(current_scene.get_node("LoadError").dialog_text)
            quit(1)
            return
        if current_scene.scene_file_path == "res://PythonGame.tscn":
            dawn = current_scene.get_node("DawnOfCivilization")
            if dawn.visible:
                break
    assert(dawn != null and dawn.visible, "Custom setup did not show Dawn of Civilization")
    assert(not current_scene.call("awaiting_human"))
    assert(setup.call("check_dawn_message", dawn.get_node("Contents/Message").text))
    dawn.get_node("Contents/Acknowledge").emit_signal("pressed")
    for step in range(100):
        await process_frame
        if current_scene.call("awaiting_human"):
            break
    assert(not dawn.visible and current_scene.call("awaiting_human"), "Custom setup did not enter gameplay")
    assert(setup.call("check_custom_setup"))
    await RenderingServer.frame_post_draw
    assert(current_scene.get_node("Map").call("unit_count") > 0)
    root.get_texture().get_image().save_png("res://../.tools/python-custom-game.png")
    print("WORLD_SETUP_SMOKE: PASS — menu, world choices, seed validation, opponents, persistence and Dawn acknowledgement")
    current_scene.queue_free()
    setup.queue_free()
    fixture.queue_free()
    await process_frame
    quit(0)
