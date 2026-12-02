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
    game.get_node("HUD/Bar/EndTurn").emit_signal("pressed")
    if not check(game.call("awaiting_human") and not game.get_node("CityRiotWarning").visible,
            "End Turn ran underneath the in-game menu"):
        return
    game_menu.get_node("Contents/Map").emit_signal("pressed")
    var map_options := game.get_node("MapOptions") as AcceptDialog
    var back := map_options.get_node("Options/Back") as BaseButton
    if not check(map_options.visible and back.visible and not game_menu.visible, "Game Menu did not open Map Options"):
        return
    var summary := map_options.get_node("Options/Summary") as Label
    var initial_options := summary.text
    map_options.get_node("Options/Grid").emit_signal("pressed")
    if not check(map_options.visible and initial_options != summary.text, "Show Grid did not update Map Options"):
        return
    map_options.get_node("Options/Grid").emit_signal("pressed")
    back.emit_signal("pressed")
    if not check(game_menu.visible and not map_options.visible, "Back did not return to Game Menu"):
        return
    game_menu.get_node("Contents/Quit").emit_signal("pressed")
    var quit_dialog := game.get_node("QuitGame") as ConfirmationDialog
    if not check(quit_dialog.visible and not game_menu.visible, "Quit Game did not ask for confirmation"):
        return
    quit_dialog.get_cancel_button().emit_signal("pressed")
    await process_frame
    if not check(not quit_dialog.visible and game.call("awaiting_human"), "Cancel did not resume the game"):
        return
    var escape := InputEventKey.new()
    escape.keycode = KEY_ESCAPE
    escape.pressed = true
    root.push_input(escape)
    if not check(quit_dialog.visible, "Escape did not open the Quit Game confirmation"):
        return
    quit_dialog.get_cancel_button().emit_signal("pressed")
    await process_frame
    game.get_node("HUD/Bar/Menu").emit_signal("pressed")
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
    if not check(retire.visible and not game_menu.visible, "Return to Main Menu did not ask for confirmation"):
        return
    game.call("toggle_observer")
    if not check(retire.visible and not game.get_node("Observer").visible, "Observer Mode opened over the confirmation"):
        return
    retire.get_cancel_button().emit_signal("pressed")
    await process_frame
    if not check(not retire.visible and current_scene == game and game.call("awaiting_human"),
            "Canceling Return to Main Menu did not resume the same game"):
        return
    game.get_node("HUD/Bar/Menu").emit_signal("pressed")
    game_menu.get_node("Contents/MainMenu").emit_signal("pressed")
    retire.get_ok_button().emit_signal("pressed")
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
    if not check(error.visible and "Could not load this game" in error.dialog_text and current_scene == menu,
            "Missing legacy save did not preserve the main menu and show an error"):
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
    if not check(not game.get_node("DawnOfCivilization").visible, "Resuming a save displayed Dawn of Civilization"):
        return
    game.call("save_game", path)
    if not check(probe.call("check_resaved", path), "Resuming changed state, routes, RNG or plans"):
        return
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-loaded-game.png")
    game.get_node("HUD/Bar/EndTurn").emit_signal("pressed")
    var riot := game.get_node("CityRiotWarning") as ConfirmationDialog
    if riot.visible:
        riot.get_ok_button().emit_signal("pressed")
    if not check(game.get_node("HUD/Bar/Save").disabled, "Save remained enabled during AI turns"):
        return
    probe.call("cleanup_ui")
    game.get_node("HUD/Bar/Menu").emit_signal("pressed")
    game.get_node("GameMenu/Contents/Quit").emit_signal("pressed")
    quit_dialog = game.get_node("QuitGame")
    if not check(quit_dialog.visible, "Quit Game did not open after resuming the save"):
        return
    print("SAVEGAME_UI_SMOKE: PASS — Save and Load, modal menu, retire confirmation, resumed state and RNG")
    quit_dialog.get_ok_button().emit_signal("pressed")
