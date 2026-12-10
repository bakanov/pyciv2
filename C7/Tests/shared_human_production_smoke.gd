extends SceneTree
# Load a fixture with Rome ready to finish a Granary and Library research complete.

func _initialize() -> void: run.call_deferred()


func check(ok: bool, message: String) -> bool:
    if not ok:
        push_error(message)
        quit(1)
    return ok


func project(game: Node, city: int) -> String:
    var data: Dictionary = JSON.parse_string(game.city_interface(city))
    return str(data.production.name)


func run() -> void:
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    var path := OS.get_environment("OPENCIV3_TEST_PRODUCTION_SAVE")
    var opened: String = shell.open_campaign(path)
    if not check(opened.is_empty(), opened): return
    var game: Node = shell.game
    if not check(project(game, 0) == "Granary", "The fixture should begin with a Granary"): return
    var ordered: String = game.command("produce 1 Settler")
    if not check("produces Settler" in ordered and project(game, 1) == "Settler", ordered): return
    var turn: String = game.command("end")
    if not check("Human turn 1 ready" in turn, turn): return
    if not check(project(game, 0) == "Library", "Rome did not pick the Library after the Granary"): return
    if not check(project(game, 1) == "Settler", "The manual Settler order was replaced"): return

    var suffix := ".c7py" if OS.has_environment("OPENCIV3_REFERENCE_ROOT") else ".c7native"
    var checkpoint := "user://production-%d%s" % [OS.get_process_id(), suffix]
    var saved: String = game.save_game(checkpoint)
    if not check(saved.begins_with("Saved"), saved): return
    var loaded: String = shell.open_campaign(checkpoint)
    if not check(loaded.is_empty(), loaded): return
    if not check(project(game, 0) == "Library" and project(game, 1) == "Settler",
            "The automatic and manual projects changed on reload"): return
    print("Human city production verified through project completion, a manual Settler order, and save reload.")
    quit()
