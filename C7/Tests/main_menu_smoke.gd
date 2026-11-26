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
    if not check(media_check.call("run"), "Python texture checks failed"):
        return
    media_check.queue_free()
    var scene := load("res://UIElements/MainMenu/main_menu.tscn") as PackedScene
    if not check(scene != null, "Main menu failed to load"):
        return
    var menu := scene.instantiate()
    root.add_child(menu)
    current_scene = menu
    await process_frame
    if "--capture-dialog" in OS.get_cmdline_user_args():
        await RenderingServer.frame_post_draw
        root.get_texture().get_image().save_png("res://../.tools/python-main-menu.png")
    var preferences := menu.get_node("Preferences") as Control
    menu.call("preferences")
    if not check(preferences.visible, "Preferences did not open"):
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
    print("MAIN_MENU_SMOKE: PASS — pressed signal opens and reopens LoadScenarioDialog at " + expected)
    menu.queue_free()
    await process_frame
    quit(0)
