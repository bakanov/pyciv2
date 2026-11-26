extends SceneTree

# Uses the real Rise of Rome BIQ and the production file-selected connection.
func _initialize() -> void:
    call_deferred("run_test")

func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error("SCENARIO_SMOKE: " + message)
        quit(1)
    return condition

func run_test() -> void:
    if not check(not ClassDB.class_exists("CSharpScript"), "Requires standard Godot"):
        return
    var assertions := Node.new()
    assertions.set_script(load("res://Tests/ScenarioAssertions.py"))
    root.add_child(assertions)
    var path: String = root.get_node("GlobalSingleton").call("ScenarioDirectory") + "/2 MP Rise of Rome.biq"
    if not check(FileAccess.file_exists(path), "Missing Rise of Rome BIQ fixture"):
        return
    change_scene_to_file("res://UIElements/MainMenu/main_menu.tscn")
    await process_frame
    await process_frame
    current_scene.get_node("%MainMenuContainer/LoadScenario").emit_signal("pressed")
    await process_frame
    if not check(current_scene.get_node("LoadScenarioDialog").visible, "Load Scenario did not open its dialog"):
        return
    current_scene.get_node("LoadScenarioDialog").emit_signal("file_selected", path)
    await process_frame
    await process_frame
    var scene := current_scene
    if not check(scene.scene_file_path.ends_with("scenario_setup.tscn"), "File selection did not enter scenario setup"):
        return
    if not check(not scene.get_node("LoadError").visible, "Scenario setup reported an import error"):
        return
    var players := scene.get_node("Background/CenterContainer/PlayerListContainer")
    if not check(players.get_child_count() == 4, "Expected four human-playable civilizations"):
        return
    var levels := scene.get_node("Background/DifficultyContainer")
    if not check(levels.get_child_count() == 8, "Expected eight difficulty levels"):
        return
    for button in players.get_children():
        if button.get("Text") == "Persia":
            button.emit_signal("pressed")
    for container in levels.get_children():
        var button := container.get_child(0)
        if button.get("Text") == "Monarch":
            button.emit_signal("pressed")
    await process_frame
    if not check("Darius" in scene.get_node("Background/CivLabel").text, "Civilization callback failed"):
        return
    for button in players.get_children():
        if not check(button.button_pressed == (button.get("Text") == "Persia"), "Civilization selection is not exclusive"):
            return
    for container in levels.get_children():
        var button := container.get_child(0)
        if not check(button.button_pressed == (button.get("Text") == "Monarch"), "Difficulty selection is not exclusive"):
            return
    var portrait: Texture2D = scene.get_node("Background/LeaderPortrait").texture
    if not check(portrait != null and portrait.get_width() == 115 and portrait.get_height() == 115, "Invalid scenario portrait"):
        return
    var missing: Texture2D = scene.get_node("Draft").call("LeaderPortrait", "Unmapped civilization")
    if not check(missing != null and missing.get_width() == 0,
            "Missing portrait should return an empty texture"):
        return
    if not check(not assertions.call("has_pending"), "Browsing committed a scenario prematurely"):
        return
    if "--capture" in OS.get_cmdline_user_args():
        await RenderingServer.frame_post_draw
        root.get_texture().get_image().save_png("res://../.tools/python-scenario-setup.png")
    scene.get_node("Background/Cancel").emit_signal("pressed")
    await process_frame
    await process_frame
    if not check(current_scene.scene_file_path.ends_with("main_menu.tscn"), "Cancel failed to return to menu"):
        return
    if not check(not assertions.call("has_pending") and assertions.call("load_path") == "", "Cancel left pending scenario state"):
        return
    # Verify commit independently; gameplay transition is covered by later engine tests.
    current_scene.get_node("LoadScenarioDialog").emit_signal("file_selected", path)
    await process_frame
    await process_frame
    var rejected: String = current_scene.get_node("Draft").call("CommitDraft", "Invalid civilization", "Monarch")
    if not check(not rejected.is_empty() and not assertions.call("has_pending"), "Invalid commit published partial player state"):
        return
    var commit_error: String = current_scene.get_node("Draft").call("CommitDraft", "Persia", "Monarch")
    if not check(commit_error.is_empty(), "Player initialization failed: " + commit_error):
        return
    if not check(assertions.call("committed", "Persia", "Monarch"), "Draft did not commit selected options"):
        return
    # Collect Python wrappers after native scenes are freed. This catches dangling
    # resources/callables which a single startup can leave undiscovered.
    for cycle in range(3):
        current_scene.get_node("Background/Cancel").emit_signal("pressed")
        await process_frame
        await process_frame
        assertions.call("collect")
        if not check(not assertions.call("has_pending"), "Return to menu retained committed state"):
            return
        current_scene.get_node("LoadScenarioDialog").emit_signal("file_selected", path)
        await process_frame
        await process_frame
        assertions.call("collect")
        if not check(not current_scene.get_node("LoadError").visible, "Repeated scenario load failed"):
            return
    current_scene.get_node("Background/Cancel").emit_signal("pressed")
    await process_frame
    await process_frame
    assertions.call("collect")
    print("SCENARIO_SMOKE: PASS — real BIQ, civilization/difficulty signals, portrait, cancel and commit")
    quit(0)
