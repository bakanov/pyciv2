extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func press_shortcut(key: Key, ctrl := true) -> void:
    var event := InputEventKey.new()
    event.keycode = key
    event.ctrl_pressed = ctrl
    event.pressed = true
    root.push_input(event)


func select_game_menu(shell: Node, label: String) -> bool:
    shell.native_interface.show_game_menu()
    var body: Control = shell.native_interface.find_child("Body", true, false)
    for button in body.get_children():
        if button is Button and button.text == label:
            button.pressed.emit()
            return true
    return false


func run() -> void:
    if DisplayServer.get_name() == "headless":
        root.size = Vector2i(1152, 768)
    if not check(not root.has_node("GlobalSingleton") and not root.has_node("LogManager")
            and not root.has_node("GlobalAudioManager"), "The standalone project loaded legacy services"):
        return
    var extensions := GDExtensionManager.get_loaded_extensions()
    if not check(extensions == PackedStringArray(["res://native/openciv3.gdextension"]),
            "Unexpected extensions in the shared project: " + str(extensions)):
        return
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    var menu: Node = shell.native_menu
    var background := menu.get_node("Control/Background") as TextureRect
    if not check(background.texture != null and background.get_node("Title").texture != null,
            "The shared menu lost its background or title artwork"):
        return
    var script_paths := []
    for node in menu.find_children("*", "", true, false):
        var script = node.get_script()
        if script is Resource:
            script_paths.append(script.resource_path)
    if not check(script_paths.is_empty(), "Unexpected scripts in the main menu's child nodes: %s" % str(script_paths)):
        return

    var output := OS.get_environment("OPENCIV3_MENU_CHECK")
    if not output.is_empty() and DisplayServer.get_name() != "headless":
        await process_frame
        await RenderingServer.frame_post_draw
        if not check(root.get_texture().get_image().save_png(output) == OK, "Could not capture menu"):
            return

    var configured := OS.get_environment("OPENCIV3_TEST_SAVE_DIRECTORY")
    if not configured.is_empty():
        menu.get_node("%MainMenuContainer/LoadGame").pressed.emit()
        var load_picker: FileDialog = shell.load_dialog
        if not check(load_picker.visible and load_picker.current_dir.simplify_path() == configured,
                "The main menu ignored SaveFolder: " + load_picker.current_dir):
            return
        load_picker.hide()

    shell.start_new_campaign("Rome", "Chieftain")
    await process_frame
    var city: Variant = JSON.parse_string(shell.game.city_interface(0))
    if not check(shell.native_menu == null and city is Dictionary and city.name == "Rome",
            "Fixed campaign failed to start: %s" % shell.game.native_status()):
        return

    var extension := ".c7py" if OS.has_environment("OPENCIV3_REFERENCE_ROOT") else ".c7native"
    var directory := "user://" if configured.is_empty() else configured
    var path := directory.path_join("menu-smoke-%d%s" % [OS.get_process_id(), extension])
    var absolute_path := ProjectSettings.globalize_path(path)
    press_shortcut(KEY_S)
    var picker: FileDialog = shell.save_dialog
    if not check(picker.visible and picker.file_mode == FileDialog.FILE_MODE_SAVE_FILE,
            "Ctrl+S did not open the save picker"):
        return
    if not configured.is_empty():
        var autosave: String = shell.autosaves.folder.path_join("Auto-Turn-000" + extension)
        if not check(picker.current_dir.simplify_path() == configured
                and autosave.begins_with(configured.path_join("autosaves") + "/"),
                "Save Game or autosaves ignored SaveFolder: %s, %s" % [picker.current_dir, autosave]):
            return
    var campaign: String = shell.game.campaign_status()
    shell.end_turn()
    if not check(shell.game.campaign_status() == campaign, "End Turn ran underneath the save picker"):
        return
    picker.file_selected.emit(absolute_path)
    if not check(FileAccess.file_exists(path) and not picker.visible, "Save picker did not write the chosen file"):
        return
    shell.game.command("units")
    await create_timer(0.10).timeout
    if not configured.is_empty() and not check(FileAccess.file_exists(
            shell.autosaves.folder.path_join("Auto-Turn-000" + extension)),
            "No initial autosave was written under SaveFolder"):
        return
    if not check(shell.hud_status.text == "Saved " + path.get_file(),
            "The save acknowledgement did not survive an internal query"):
        return
    press_shortcut(KEY_L)
    picker = shell.load_dialog
    if not check(picker.visible and picker.current_file == path.get_file(), "Ctrl+L did not prefill the latest save"):
        return
    picker.file_selected.emit(absolute_path + ".missing")
    if not check(shell.file_error.visible and shell.game.campaign_status() == campaign,
            "A failed in-game load did not preserve the current campaign"):
        return
    shell.file_error.hide()
    shell.game.auto_play(1)
    if not check(shell.game.campaign_status() != campaign, "The fixture failed to advance one turn"):
        return
    var before_failure: String = shell.game.campaign_status()
    var city_before_failure: String = shell.game.city_interface(0)
    var map: Node = shell.game.get_node("Map")
    shell.game.center_on_tile(40, 20)
    var camera_before_failure: Vector2 = map.tile_screen_position(40, 20)
    var corrupt_path := absolute_path + ".invalid.c7native"
    var corrupt := FileAccess.open(corrupt_path, FileAccess.WRITE)
    if not check(corrupt != null, "Could not write an invalid command journal"):
        return
    corrupt.store_buffer(PackedByteArray([79, 80, 69, 78, 67, 86, 51, 0]))
    corrupt.store_32(1)
    corrupt.store_string("Rome\nChieftain\ninvalid-checkpoint-command")
    corrupt.close()
    var failure_result: String = shell.open_campaign(corrupt_path)
    DirAccess.remove_absolute(corrupt_path)
    if not check(not failure_result.is_empty() and shell.game.campaign_status() == before_failure
            and shell.game.city_interface(0) == city_before_failure
            and camera_before_failure.is_equal_approx(map.tile_screen_position(40, 20)),
            "An invalid command journal displaced the active campaign"):
        return
    if not check(select_game_menu(shell, "Load Game") and picker.visible, "In-game Load Game did not open"):
        return
    shell.game.center_on_tile(40, 20)
    picker.file_selected.emit(absolute_path)
    if not check(shell.game.campaign_status() == campaign and not shell.file_error.visible,
            "Loading in-game did not restore the saved campaign"):
        return
    if not check(shell.hud_status.text == "Loaded " + path.get_file(),
            "The load acknowledgement did not identify the chosen file"):
        return
    var capital: Vector2 = shell.game.get_node("Map").tile_screen_position(int(city.x), int(city.y))
    if not check(capital.distance_to(root.get_visible_rect().get_center()) <= 1.0,
            "Loading the Quick Start checkpoint did not center its capital"):
        return

    press_shortcut(KEY_M)
    var title := shell.native_interface.find_child("MenuTitle", true, false) as Label
    if not check(shell.native_interface.visible and title != null and title.text == "Game Menu",
            "Ctrl+M did not open Game Menu"):
        return
    shell.native_interface.hide()
    press_shortcut(KEY_D, false)
    title = shell.native_interface.find_child("MenuTitle", true, false) as Label
    if not check(shell.native_interface.visible and title != null and title.text == "Disband Unit",
            "D did not open disband confirmation"):
        return
    shell.native_interface.hide()
    press_shortcut(KEY_ESCAPE, false)
    if not check(shell.leave_dialog.visible and shell.leave_dialog.title == "Quit Game",
            "Escape did not ask for quit confirmation"):
        return
    shell.leave_dialog.get_cancel_button().pressed.emit()
    await process_frame
    if not check(current_scene == shell and not shell.leave_dialog.visible, "Cancel did not resume the game"):
        return
    shell.game.command("select 1")
    shell.refresh_unit_hud()
    shell.unit_buttons.skip.pressed.emit()
    shell.refresh_unit_hud()
    if not check(shell.game.campaign_status() == campaign and int(shell.unit_data.available) == 0,
            "Skip did not clear the unit's remaining orders"):
        return
    if not check(shell.open_campaign(path).is_empty(), "Could not reload the turn shortcut fixture"):
        return
    shell.game.command("select 1")
    shell.refresh_unit_hud()
    shell.next_turn_button.grab_focus()
    press_shortcut(KEY_ENTER, false)
    if not check(shell.game.campaign_status() == campaign, "Enter ended the turn while orders were waiting"):
        return
    press_shortcut(KEY_SPACE, false)
    if not check(shell.game.campaign_status() == campaign and int(shell.unit_data.available) == 0,
            "Space did not skip the waiting unit before the end of the turn"):
        return
    press_shortcut(KEY_ENTER, false)
    if not check("Turn 1" in shell.game.campaign_status(), "Enter did not end a turn with no orders waiting"):
        return
    shell.game.get_node("Map").finish_movement()
    await process_frame
    press_shortcut(KEY_Q)
    if not check(shell.leave_dialog.visible and shell.leave_dialog.title == "Return to Main Menu",
            "Ctrl+Q did not ask for confirmation before returning to the main menu"):
        return
    shell.leave_dialog.confirmed.emit()
    await scene_changed
    shell = current_scene
    menu = shell.native_menu
    menu.get_node("%MainMenuContainer/LoadGame").pressed.emit()
    picker = shell.load_dialog
    if not check(picker.visible and picker.current_file == path.get_file(),
            "Main menu Load Game did not remember the last save"):
        return
    picker.file_selected.emit(absolute_path + ".missing")
    var failure: AcceptDialog = shell.file_error
    if not check(shell.native_menu == menu and failure.visible and failure.title == "Could not load game",
            "An unsuccessful load did not return to the menu"):
        return
    failure.confirmed.emit()
    failure.hide()
    await process_frame
    menu.get_node("%MainMenuContainer/LoadGame").pressed.emit()
    picker.file_selected.emit(absolute_path)
    city = JSON.parse_string(shell.game.city_interface(0))
    DirAccess.remove_absolute(absolute_path)
    if not check(shell.native_menu == null and city is Dictionary and city.name == "Rome",
            "The picker did not load the chosen file: %s" % shell.game.native_status()):
        return
    if OS.has_environment("OPENCIV3_EXPECT_SHUTDOWN_WAV"):
        shell.preview_audio("Sfx", "extra.warrior.victory")
        if not check(shell.preview_player.playing and shell.preview_player.stream is AudioStreamWAV,
                "The WAV test sample did not start"):
            return
    shell.confirm_leave_campaign(true)
    shell.leave_dialog.confirmed.emit()
    if not check(not shell.preview_player.playing and shell.preview_player.stream == null,
            "The confirmed quit left the preview stream active"):
        return
    print("SHARED_MENU_SMOKE PASS")
