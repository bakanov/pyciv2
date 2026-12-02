extends SceneTree

# Run with standard Godot --headless --path C7 --script res://Tests/main_menu_smoke.gd.
# Uses the production scene, autoloads, media, and saved signal connections.
func _initialize() -> void:
    call_deferred("run_test")

func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error("MAIN_MENU_SMOKE: " + message)
        quit(1)
    return condition

func run_test() -> void:
    if not check(not ClassDB.class_exists("CSharpScript"), "Test must run without .NET support"):
        return
    var extensions := GDExtensionManager.get_loaded_extensions()
    if not check("res://addons/py4godot/python.gdextension" in extensions, "py4godot is not loaded"):
        return
    for extension in extensions:
        if not check("pocketpy" not in extension.to_lower(), "PocketPy must remain disabled"):
            return
    var media_check := Node.new()
    media_check.set_script(load("res://Tests/MediaSmoke.py"))
    root.add_child(media_check)
    var media_root: String = media_check.call("start_without_media")
    if not check(not media_root.is_empty(), "Original Civilization III installation is unavailable"):
        return
    var scene := load("res://UIElements/MainMenu/main_menu.tscn") as PackedScene
    if not check(scene != null, "Main menu failed to load"):
        return
    var menu := scene.instantiate()
    root.add_child(menu)
    current_scene = menu
    await process_frame
    if not check(menu.get_node("%NoCiv3Options").visible and not menu.get_node("%MainMenuContainer").visible,
            "Missing media should show the installation picker"):
        return
    menu.get_node("%NoCiv3Options/SetCiv3Home").emit_signal("pressed")
    var picker := menu.get_node("SetCiv3HomeDialog") as FileDialog
    if not check(picker.visible, "The installation picker did not open"):
        return
    picker.hide()
    picker.emit_signal("dir_selected", media_root.path_join("Conquests"))
    var error := menu.get_node("LoadError") as AcceptDialog
    if not check(error.visible and "Conquests/conquests.biq" in error.dialog_text,
            "The incomplete installation did not identify its missing rules file"):
        return
    error.hide()
    picker.emit_signal("dir_selected", media_root)
    await process_frame
    await process_frame
    menu = current_scene
    if not check(not menu.get_node("%NoCiv3Options").visible and menu.get_node("%MainMenuContainer").visible,
            "Selecting the original installation did not enable the main menu"):
        return
    if not check(media_check.call("run"), "Original PCX texture check failed"):
        return
    if "--capture-dialog" in OS.get_cmdline_user_args():
        await RenderingServer.frame_post_draw
        root.get_texture().get_image().save_png("res://../.tools/python-main-menu.png")
    var preferences := menu.get_node("Preferences") as Control
    menu.call("preferences")
    if not check(preferences.visible, "Preferences did not open"):
        return
    var music := preferences.get_node("Background/Rows/AudioSection/MusicVolumeRow/MusicVolume") as HSlider
    var settings := root.get_node("GlobalSingleton")
    var before_key := music.value
    music.grab_focus()
    var left := InputEventKey.new()
    left.keycode = KEY_LEFT
    left.physical_keycode = KEY_LEFT
    left.pressed = true
    root.push_input(left, true)
    await process_frame
    var keyed_volume := int(music.value)
    if not check(music.value < before_key and settings.call("ReadAudioVolume", "MusicVolume") == keyed_volume,
            "Keyboard audio adjustment was not saved"):
        return
    music.drag_started.emit()
    music.value = 83
    if not check(settings.call("ReadAudioVolume", "MusicVolume") == keyed_volume, "Audio was saved during a drag"):
        return
    music.drag_ended.emit(true)
    if not check(settings.call("ReadAudioVolume", "MusicVolume") == 83, "Drag release did not save audio volume"):
        return
    if "--capture-dialog" in OS.get_cmdline_user_args():
        await RenderingServer.frame_post_draw
        root.get_texture().get_image().save_png("res://../.tools/python-preferences.png")
    preferences.get_node("Background/Close").emit_signal("pressed")
    if not check(not preferences.visible, "Preferences did not close"):
        return
    var button := menu.get_node("%MainMenuContainer/LoadScenario") as BaseButton
    var dialog := menu.get_node("LoadScenarioDialog") as FileDialog
    if not check(button.is_visible_in_tree(), "Load Scenario button is hidden"):
        return
    if not check(not dialog.visible, "Scenario dialog should start hidden"):
        return
    if not check(button.is_connected("pressed", Callable(menu, "open_scenarios")), "Missing production pressed connection"):
        return
    if "--capture-dialog" in OS.get_cmdline_user_args():
        # Exercise Godot's input dispatch and hit testing in the graphical run.
        # Let closing Preferences update GUI hit testing before injecting input.
        await process_frame
        await RenderingServer.frame_post_draw
        var position := button.get_global_rect().get_center()
        var motion := InputEventMouseMotion.new()
        motion.position = position
        motion.global_position = position
        Input.parse_input_event(motion)
        for down in [true, false]:
            var event := InputEventMouseButton.new()
            event.button_index = MOUSE_BUTTON_LEFT
            event.pressed = down
            event.position = position
            event.global_position = position
            Input.parse_input_event(event)
            await process_frame
    else:
        button.emit_signal("pressed")
    await process_frame
    if not check(dialog.visible, "Load Scenario did not open its dialog"):
        return
    if not check(dialog.file_mode == FileDialog.FILE_MODE_OPEN_FILE, "Dialog is not in open-file mode"):
        return
    if not check(dialog.access == FileDialog.ACCESS_FILESYSTEM, "Dialog cannot browse scenario files"):
        return
    var expected: String = root.get_node("GlobalSingleton").call("ScenarioDirectory")
    if not check(dialog.current_dir == expected, "Incorrect scenario directory: " + dialog.current_dir):
        return
    if "--capture-dialog" in OS.get_cmdline_user_args():
        await RenderingServer.frame_post_draw
        var image := dialog.get_texture().get_image()
        if not check(image.save_png("res://../.tools/load-scenario-dialog.png") == OK, "Failed to capture dialog"):
            return
    dialog.hide()
    button.emit_signal("pressed")
    await process_frame
    if not check(dialog.visible, "Scenario dialog did not reopen"):
        return
    dialog.hide()
    var player := root.get_node("GlobalAudioManager/MusicPlayer") as AudioStreamPlayer
    if not check(not auto_accept_quit and player.playing, "Window close must be handled while menu music is playing"):
        return
    root.close_requested.emit()
    if not check(not player.playing and player.stream == null, "Closing the window did not stop menu music"):
        return
    menu.call("quit_game")
    menu.call("click")
    for channel in root.get_node("GlobalAudioManager").get_children():
        if channel is AudioStreamPlayer and not check(not channel.playing and channel.stream == null,
                "Playback restarted during shutdown"):
            return
    print("MAIN_MENU_SMOKE: PASS — Load Scenario dialog and window-close audio cleanup")
    await create_timer(2.0).timeout
    check(false, "Window close did not finish shutting down")
