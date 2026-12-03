extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func open_scenario(shell: Node, scenario: String, blocked_autosave := "") -> bool:
    var menu: Node = shell.native_menu
    menu.get_node("%MainMenuContainer/LoadScenario").pressed.emit()
    menu.scenario_dialog.file_selected.emit(scenario)
    await process_frame
    var difficulty := menu.find_child("Difficulty", true, false) as OptionButton
    if difficulty == null:
        return false
    var start := menu.find_child("StartScenario", true, false) as Button
    start.pressed.emit()
    if not blocked_autosave.is_empty() and shell.autosaves != null:
        shell.autosaves.folder = blocked_autosave
    await create_timer(0.25).timeout
    return shell.native_menu == null


func run() -> void:
    root.size = Vector2i(1152, 768)
    var scenario := OS.get_environment("OPENCIV3_TEST_BIQ")
    if not check(FileAccess.file_exists(scenario), "Set OPENCIV3_TEST_BIQ to the Rise of Rome scenario"):
        return
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    var menu: Node = shell.native_menu
    menu.get_node("%MainMenuContainer/Preferences").pressed.emit()
    var prefs := menu.get_node("PreferencesPanel")
    var master := prefs.find_child("MasterVolume", true, false) as HSlider
    var music := prefs.find_child("MusicVolume", true, false) as HSlider
    var saves := prefs.find_child("AutosaveCount", true, false) as SpinBox
    master.value = 33
    music.value = 0
    saves.value = 1
    var master_bus := AudioServer.get_bus_index("Master")
    var music_bus := AudioServer.get_bus_index("Music")
    if not check(is_equal_approx(AudioServer.get_bus_volume_db(master_bus), linear_to_db(0.33))
            and music_bus >= 0 and AudioServer.is_bus_mute(music_bus), "Volume sliders did not update Godot audio"):
        return
    shell.preview_audio("UI", "buttons.button_1")
    if not check(shell.preview_player.stream != null and shell.preview_player.bus == "UI",
            "The interface sound preview did not use the installed Civilization III audio"):
        return
    prefs.close()
    await process_frame
    var blocked := "user://blocked-autosave-%d" % OS.get_process_id()
    var blocker := FileAccess.open(blocked, FileAccess.WRITE)
    if not check(blocker != null, "Could not create the file blocking the autosave directory"):
        return
    blocker.close()
    if not check(await open_scenario(shell, scenario, ProjectSettings.globalize_path(blocked)),
            "Could not start scenario with research prompts enabled"):
        DirAccess.remove_absolute(blocked)
        return
    DirAccess.remove_absolute(blocked)
    if not check(shell.hud_status.text.begins_with("Autosave failed:") and not shell.file_error.visible,
            "An autosave failure should warn in the HUD without opening a blocking dialog"):
        return
    var title := shell.native_interface.find_child("MenuTitle", true, false) as Label
    if not check(shell.native_interface.visible and title != null and title.text == "Science Advisor"
            and " | Research None | " in shell.game.campaign_status(), "Research prompt was not shown"):
        return
    var panel: Control = shell.native_interface
    var choices := panel.find_child("ResearchPromptChoices", true, false) as OptionButton
    var picture := panel.find_child("ResearchBigPicture", true, false) as Button
    if not check(choices != null and choices.item_count > 0 and picture != null, "Research prompt actions are missing"):
        return
    picture.pressed.emit()
    await process_frame
    var close := panel.find_child("CloseScienceAdvisor", true, false) as Button
    if not check(close != null, "Big Picture did not open the Science Advisor"):
        return
    close.pressed.emit()
    await process_frame
    var confirm := panel.find_child("ConfirmResearchPrompt", true, false) as Button
    if not check(confirm != null, "Closing Big Picture without a choice did not return to the prompt"):
        return
    confirm.pressed.emit()
    if not check(not panel.visible and " | Research None | " not in shell.game.campaign_status(),
            "The prompt did not confirm the selected technology"):
        return
    shell.native_interface.show_game_menu()
    for button in shell.native_interface.find_children("*", "Button", true, false):
        if button.text == "Preferences":
            button.pressed.emit()
            break
    prefs = shell.native_interface.get_node("PreferencesPanel")
    prefs.find_child("ResearchPrompts", true, false).button_pressed = false
    prefs.close()
    reload_current_scene()
    await scene_changed
    shell = current_scene
    if not check(not shell.prompt_for_research() and shell.autosave_count() == 1
            and shell.audio_volume("Master") == 33 and AudioServer.is_bus_mute(music_bus),
            "Preferences did not survive reloading the scene"):
        return
    if not check(await open_scenario(shell, scenario), "Could not start scenario with automatic research"):
        return
    if not check(not shell.native_interface.visible and " | Research None | " not in shell.game.campaign_status(),
            "Automatic research did not begin without opening the Science Advisor"):
        return

    reload_current_scene()
    await scene_changed
    shell = current_scene
    shell.start_new_campaign("Rome", "Chieftain")
    await create_timer(0.25).timeout
    var folder: String = shell.autosaves.folder
    var extension: String = shell.autosaves.extension
    var initial := folder.path_join("Auto-Turn-000." + extension)
    var first := folder.path_join("Auto-Turn-001." + extension)
    var second := folder.path_join("Auto-Turn-002." + extension)
    if not check(FileAccess.file_exists(initial), "Initial turn autosave was not written"):
        return
    if not check(shell.hud_status.text.is_empty(), "An automatic checkpoint appeared in the campaign HUD"):
        return
    shell.game.auto_play(1)
    await create_timer(0.25).timeout
    if not check(FileAccess.file_exists(first), "Turn 1 autosave was not written"):
        return
    shell.game.auto_play(1)
    await create_timer(0.25).timeout
    if not check(FileAccess.file_exists(initial) and FileAccess.file_exists(second) and not FileAccess.file_exists(first),
            "Autosave retention did not keep the initial and latest turns"):
        return
    shell.set_preference("game", "autosave_count", 0)
    shell.game.auto_play(1)
    await create_timer(0.25).timeout
    if not check(FileAccess.file_exists(initial) and DirAccess.get_files_at(folder).size() == 1,
            "Setting zero recent autosaves did not retain only the initial turn"):
        return
    print("SHARED_PREFERENCES PASS")
    quit()
