extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func campaign_state(game: Node) -> Array:
    return [game.campaign_status(), game.command("units"), game.command("cities"), game.command("map")]


func run() -> void:
    root.size = Vector2i(1152, 768)
    var fixture := OS.get_environment("OPENCIV3_TEST_PYTHON_SAVE")
    if not check(FileAccess.file_exists(fixture), "Set OPENCIV3_TEST_PYTHON_SAVE to a Python campaign save"):
        return
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    shell.set_preference("game", "prompt_for_research", false)
    var input := "user://imported-python.c7py"
    if not check(DirAccess.copy_absolute(fixture, ProjectSettings.globalize_path(input)) == OK,
            "Could not copy the Python fixture"):
        return
    var error: String = shell.open_campaign(input)
    if not check(error.is_empty(), error):
        return
    await create_timer(0.25).timeout
    var game: Node = shell.game
    var snapshot: Array = campaign_state(game)
    var expected_status := OS.get_environment("OPENCIV3_TEST_PYTHON_STATUS")
    if expected_status.is_empty():
        expected_status = "78 cities"
    if not check("Turn 1" in snapshot[0] and expected_status in snapshot[0],
            "Did not restore the expected Python campaign: " + str(snapshot[0])):
        return
    var frame: Array = game.city_map_data(0)
    var classic_unit := ""
    for path in frame[1]:
        if path.to_lower().ends_with(".flc"):
            classic_unit = path
            break
    if not check(not classic_unit.is_empty() and not shell.hud_atlas.load_unit(classic_unit).is_empty(),
            "The restored campaign did not load original Civilization III sprites"):
        return
    var autosave: String = shell.autosaves.latest
    if not check(FileAccess.file_exists(autosave), "Rust skipped the autosave for an imported campaign"):
        return
    var next: String = game.command("end")
    if not check("Turn 2" in next, "Imported campaign failed to advance: " + next):
        return
    var expected: Array = campaign_state(game)
    var checkpoint := "user://imported-checkpoint.c7native"
    var saved: String = game.save_game(checkpoint)
    if not check(saved.begins_with("Saved "), saved):
        return
    DirAccess.remove_absolute(ProjectSettings.globalize_path(input))
    var loaded: String = game.load_game(autosave)
    if not check(loaded.begins_with("Loaded ") and campaign_state(game) == snapshot,
            "Autosave depended on the removed Python file: " + loaded):
        return
    loaded = game.load_game(checkpoint)
    if not check(loaded.begins_with("Loaded ") and campaign_state(game) == expected,
            "Reload did not restore the imported snapshot plus its commands: " + loaded):
        return
    var corrupt := "user://truncated-checkpoint.c7native"
    var truncated := FileAccess.get_file_as_bytes(checkpoint).slice(0, 20)
    var file := FileAccess.open(corrupt, FileAccess.WRITE)
    file.store_buffer(truncated)
    file.close()
    loaded = game.load_game(corrupt)
    if not check(loaded.begins_with("Native load error:") and campaign_state(game) == expected,
            "A truncated checkpoint changed the active campaign"):
        return
    print("IMPORTED_CHECKPOINT_SMOKE PASS")
    quit()
