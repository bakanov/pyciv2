extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func run_test() -> void:
    assert(not ClassDB.class_exists("CSharpScript"))
    change_scene_to_file("res://UIElements/MainMenu/main_menu.tscn")
    await process_frame
    await process_frame
    var path: String = root.get_node("GlobalSingleton").call("ScenarioDirectory") + "/2 MP Rise of Rome.biq"
    var load_button := current_scene.get_node("%MainMenuContainer/LoadScenario") as BaseButton
    var dialog := current_scene.get_node("LoadScenarioDialog") as FileDialog
    load_button.emit_signal("pressed")
    await process_frame
    if not dialog.visible:
        push_error("SCENARIO_GAMEPLAY_SMOKE: Load Scenario did not open its dialog")
        quit(1)
        return
    dialog.hide()
    dialog.emit_signal("file_selected", path)
    await process_frame
    await process_frame
    current_scene.call("select_civilization", "Rome")
    current_scene.call("select_difficulty", "Monarch")
    current_scene.get_node("Background/Confirm").emit_signal("pressed")
    var deadline := Time.get_ticks_msec() + 20000
    while Time.get_ticks_msec() < deadline:
        await process_frame
        if current_scene != null and current_scene.scene_file_path == "res://PythonGame.tscn" and current_scene.call("awaiting_human"):
            if "--capture" in OS.get_cmdline_user_args():
                await RenderingServer.frame_post_draw
                root.get_texture().get_image().save_png("res://../.tools/python-gameplay.png")
            print("SCENARIO_GAMEPLAY_SMOKE: PASS — Load Scenario → setup → Python gameplay → human turn")
            quit(0)
            return
    push_error("SCENARIO_GAMEPLAY_SMOKE: scenario confirmation did not reach Python gameplay")
    quit(1)
