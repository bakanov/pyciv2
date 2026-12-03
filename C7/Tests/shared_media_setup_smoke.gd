extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func run() -> void:
    root.size = Vector2i(1152, 768)
    var install := OS.get_environment("OPENCIV3_TEST_MEDIA")
    var scenario := OS.get_environment("OPENCIV3_TEST_BIQ")
    if not check(DirAccess.dir_exists_absolute(install) and FileAccess.file_exists(scenario),
            "Set OPENCIV3_TEST_MEDIA and OPENCIV3_TEST_BIQ to the installation and Rise of Rome scenario"):
        return
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    var menu: Node = shell.native_menu
    var buttons := menu.get_node("%MainMenuContainer")
    if not check(shell.classic_media_directory.is_empty() and not buttons.get_node("QuickStart").visible
            and menu.get_node("%MissingMedia").visible, "A fresh installation did not offer to locate the game files"):
        return
    buttons.get_node("LocateMedia").pressed.emit()
    var picker: FileDialog = menu.media_dialog
    if not check(picker.visible and picker.file_mode == FileDialog.FILE_MODE_OPEN_DIR,
            "Locate Civilization III Files did not open a directory picker"):
        return
    picker.dir_selected.emit(ProjectSettings.globalize_path("user://"))
    var error: AcceptDialog
    for child in menu.get_children():
        if child is AcceptDialog and child.title == "Could not use this installation":
            error = child
            break
    if not check(error != null and error.visible and "Conquests/conquests.biq" in error.dialog_text
            and current_scene == shell, "An invalid selection did not explain which files were missing"):
        return
    error.hide()
    buttons.get_node("LocateMedia").pressed.emit()
    picker.dir_selected.emit(install)
    await scene_changed
    shell = current_scene
    menu = shell.native_menu
    buttons = menu.get_node("%MainMenuContainer")
    if not check(shell.classic_media_directory == install and buttons.get_node("QuickStart").visible
            and not menu.get_node("%MissingMedia").visible, "The selected directory did not persist across reload"):
        return
    var render_inputs: Dictionary = JSON.parse_string(shell.game.debug_render_inputs())
    if not check(shell.unit_panel.get_node("Frame").texture != null and render_inputs.minimap.frame_loaded,
            "The Rust HUD did not load the original status and minimap frames after selecting media"):
        return
    buttons.get_node("LoadScenario").pressed.emit()
    if not check(menu.scenario_dialog.current_dir == scenario.get_base_dir(),
            "The scenario picker did not start in the selected installation"):
        return
    menu.scenario_dialog.file_selected.emit(scenario)
    await process_frame
    var difficulty := menu.find_child("Difficulty", true, false) as OptionButton
    if not check(difficulty != null, "The gameplay backend could not read the selected installation's scenario"):
        return
    var start := menu.find_child("StartScenario", true, false) as Button
    start.pressed.emit()
    await process_frame
    var status: String = shell.game.command("status")
    if not check("350 BC" in status and "77 cities" in status, status):
        return
    print("SHARED_MEDIA_SETUP PASS")
    quit()
