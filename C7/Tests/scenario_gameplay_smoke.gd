extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func scenario_texture_ids(game: Node) -> Array[int]:
    var background := game.get_node("City/Background") as TextureRect
    var button := game.get_node("City/Contents/Close") as TextureButton
    return [background.texture.get_instance_id(), button.texture_normal.get_instance_id()]

func run_test() -> void:
    assert(not ClassDB.class_exists("CSharpScript"))
    var assertions := Node.new()
    assertions.set_script(load("res://Tests/ScenarioAssertions.py"))
    root.add_child(assertions)
    if not assertions.call("configure_classic_media"):
        push_error("SCENARIO_GAMEPLAY_SMOKE: Configure CIV3_HOME with classic media")
        quit(1)
        return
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
            assert(not current_scene.get_node("DawnOfCivilization").visible)
            await RenderingServer.frame_post_draw
            if int(current_scene.get_node("Map").call("unit_sprite_count")) < 1:
                push_error("SCENARIO_GAMEPLAY_SMOKE: No classic scenario unit sprites were drawn")
                quit(1)
                return
            if "--capture" in OS.get_cmdline_user_args():
                root.get_texture().get_image().save_png("res://../.tools/python-gameplay.png")
            var research := current_scene.get_node("Research") as ConfirmationDialog
            if research.visible:
                research.get_ok_button().emit_signal("pressed")
            current_scene.call("open_city", 47, 67) # Roma in the original Rise of Rome map.
            if not current_scene.get_node("City").visible:
                push_error("SCENARIO_GAMEPLAY_SMOKE: Roma's city screen did not open")
                quit(1)
                return
            await RenderingServer.frame_post_draw
            var texture_ids := scenario_texture_ids(current_scene)
            current_scene.call("close_city")
            current_scene.call("back_to_menu")
            await scene_changed
            for id in texture_ids:
                if is_instance_id_valid(id):
                    push_error("SCENARIO_GAMEPLAY_SMOKE: a scenario UI texture survived return to the menu")
                    quit(1)
                    return
            print("SCENARIO_GAMEPLAY_SMOKE: PASS — Load Scenario, human turn with classic unit sprites, and texture cleanup on return to menu")
            quit(0)
            return
    push_error("SCENARIO_GAMEPLAY_SMOKE: scenario confirmation did not reach Python gameplay")
    quit(1)
