extends SceneTree

var probe: Node

func _initialize() -> void:
    call_deferred("run_test")

func check(value: bool, message: String) -> bool:
    if not value:
        push_error("SAVEGAME_UI_SMOKE: " + message)
        probe.call("cleanup_ui")
        quit(1)
    return value

func click_at(position: Vector2) -> void:
    var motion := InputEventMouseMotion.new()
    motion.position = position
    motion.global_position = position
    Input.parse_input_event(motion)
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = position
        event.global_position = position
        event.button_index = MOUSE_BUTTON_LEFT
        event.pressed = pressed
        Input.parse_input_event(event)
        await process_frame

func run_test() -> void:
    assert(not ClassDB.class_exists("CSharpScript"))
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
    probe = Node.new()
    probe.set_script(load("res://Tests/SaveGameSmoke.py"))
    root.add_child(probe)
    var game: Node = load("res://PythonGame.tscn").instantiate()
    root.add_child(game)
    current_scene = game
    for frame in range(20):
        await process_frame
        if game.call("awaiting_human"):
            break
    var path: String = probe.call("prepare_ui")
    if not check(game.call("awaiting_human"), "No human turn"):
        return
    await click_at(game.get_node("HUD/Bar/Save").get_global_rect().get_center())
    var save_dialog := game.get_node("SaveDialog") as FileDialog
    if not check(save_dialog.visible and save_dialog.file_mode == FileDialog.FILE_MODE_SAVE_FILE, "Save button did not open file dialog"):
        return
    await RenderingServer.frame_post_draw
    save_dialog.get_texture().get_image().save_png("res://../.tools/python-save-dialog.png")
    save_dialog.current_path = path
    save_dialog.get_ok_button().emit_signal("pressed")
    await process_frame
    if not check(probe.call("capture_saved", path), "Saved state differs from current game"):
        return
    game.get_node("HUD/Bar/Menu").emit_signal("pressed")
    var game_menu := game.get_node("GameMenu") as AcceptDialog
    if not check(game_menu.visible, "In-game menu did not open"):
        return
    game_menu.get_node("Contents/Load").emit_signal("pressed")
    var in_game_load := game.get_node("LoadDialog") as FileDialog
    if not check(in_game_load.visible and in_game_load.current_file == "game.c7py", "In-game Load did not prefill the latest save"):
        return
    in_game_load.hide()
    game.get_node("HUD/Bar/Menu").emit_signal("pressed")
    game_menu.get_node("Contents/Preferences").emit_signal("pressed")
    var preferences := game.get_node_or_null("HUD/Preferences") as Control
    if not check(preferences != null and preferences.visible, "In-game Preferences did not open"):
        return
    preferences.hide()
    game.get_node("HUD/Bar/Menu").emit_signal("pressed")
    game_menu.get_node("Contents/Retire").emit_signal("pressed")
    var retire := game.get_node("Retire") as ConfirmationDialog
    if not check(retire.visible, "Retire did not ask for confirmation"):
        return
    retire.hide()
    game.get_node("HUD/Bar/Menu").emit_signal("pressed")
    game_menu.get_node("Contents/MainMenu").emit_signal("pressed")
    for frame in range(10):
        await process_frame
        if current_scene != null and current_scene.name == "MainMenu":
            break
    var menu := current_scene
    if not check(menu != null and menu.has_node("LoadDialog"), "Main menu missing"):
        return
    await click_at(menu.get_node("%MainMenuContainer/LoadGame").get_global_rect().get_center())
    var load_dialog := menu.get_node("LoadDialog") as FileDialog
    if not check(load_dialog.visible and load_dialog.current_file == "game.c7py", "Load Game did not open at latest save"):
        return
    load_dialog.hide()
    load_dialog.emit_signal("file_selected", path + ".json")
    var error := menu.get_node("LoadError") as AcceptDialog
    if not check(error.visible and "Legacy" in error.dialog_text, "Legacy file was not rejected clearly"):
        return
    error.hide()
    load_dialog.emit_signal("file_selected", probe.call("invalid_save"))
    if not check(error.visible and current_scene == menu, "Invalid save did not preserve menu and show error"):
        return
    error.hide()
    load_dialog.emit_signal("file_selected", path)
    for frame in range(30):
        await process_frame
        if current_scene != null and current_scene.name == "PythonGame" and current_scene.call("awaiting_human"):
            break
    game = current_scene
    if not check(game != null and game.name == "PythonGame" and game.call("awaiting_human"), "Save did not resume Python gameplay"):
        return
    game.call("save_game", path)
    if not check(probe.call("check_resaved", path), "Resuming changed state, routes, RNG or plans"):
        return
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-loaded-game.png")
    game.get_node("HUD/Bar/EndTurn").emit_signal("pressed")
    if game.get_node("Research").visible:
        game.get_node("Research/Contents/Defer").emit_signal("pressed")
    if not check(game.get_node("HUD/Bar/Save").disabled, "Save remained enabled during AI turns"):
        return
    probe.call("cleanup_ui")
    print("SAVEGAME_UI_SMOKE: PASS — Save dialog, in-game menu and controls, load recovery, resumed state and RNG")
    quit(0)
