extends SceneTree

# From C7: PYTHONPATH=. python Tests/make_victory_fixtures.py /path/to/fixtures
# Set OPENCIV3_TEST_VICTORY_DIR to that directory.


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func button_named(panel: Node, caption: String) -> Button:
    for button in panel.find_children("*", "Button", true, false):
        if button.text == caption:
            return button
    return null


func click_caption(panel: Node, caption: String) -> bool:
    var button := button_named(panel, caption)
    if button == null or button.disabled:
        return false
    button.pressed.emit()
    return true


func shown_title(panel: Node) -> String:
    var title := panel.find_child("MenuTitle", true, false) as Label
    return title.text if panel.visible and title != null else ""


func press_key(key: Key) -> void:
    var event := InputEventKey.new()
    event.keycode = key
    event.pressed = true
    root.push_input(event)


func run() -> void:
    root.size = Vector2i(850, 580)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    await create_timer(0.10).timeout
    var directory := OS.get_environment("OPENCIV3_TEST_VICTORY_DIR")
    if not check(DirAccess.dir_exists_absolute(directory), "Set OPENCIV3_TEST_VICTORY_DIR"):
        return
    var panel: Control = shell.native_interface
    var game: Node = shell.game
    var result: String = shell.open_campaign(directory.path_join("time-limit.c7py"))
    if not check(result.is_empty(), result):
        return
    shell.set_unit_animations(false)
    shell.set_preference("game", "prompt_for_research", false)
    press_key(KEY_F8)
    var frame := panel.find_child("Frame", true, false) as PanelContainer
    await process_frame
    if not check(shown_title(panel) == "Victory Status" and frame != null
            and frame.get_theme_stylebox("panel") is StyleBoxTexture
            and root.get_visible_rect().encloses(frame.get_global_rect()),
            "The victory standings did not load the classic art or fit the window"):
        return
    press_key(KEY_ESCAPE)
    if not check(shown_title(panel).is_empty(), "Escape did not close Victory Status"):
        return
    press_key(KEY_F8)
    if not check(click_caption(panel, "Space Race"), "The Space Race screen was unavailable"):
        return
    var launch := button_named(panel, "Launch Spaceship")
    if not check(launch != null and launch.disabled, "An unfinished spaceship could be launched"):
        return
    press_key(KEY_ESCAPE)
    if not check(shown_title(panel).is_empty(), "Escape did not close Space Race"):
        return

    await process_frame
    shell.next_turn_button.pressed.emit()
    await create_timer(0.10).timeout
    var data: Dictionary = JSON.parse_string(game.unit_interface())
    var winner: Dictionary = data.victory
    if not check(shown_title(panel) in ["Victory", "Game Over"] and winner.get("kind") == "time limit"
            and int(winner.turn) == 1 and data.active and click_caption(panel, "Keep Playing"),
            "The time limit did not declare a winner and leave a playable turn: " + game.native_status()):
        return
    var final_score := recorded_score(game)
    shell.next_turn_button.pressed.emit()
    await create_timer(0.10).timeout
    data = JSON.parse_string(game.unit_interface())
    if not check(shown_title(panel).is_empty() and int(data.turn) == 2 and data.victory == winner
            and not final_score.is_empty() and recorded_score(game) == final_score,
            "Keeping playing changed or repeated the recorded victory or score"):
        return
    if not check(round_trip(shell, winner), "The time-limit result did not survive a checkpoint"):
        return
    result = shell.open_campaign(directory.path_join("completed.c7py"))
    await create_timer(0.10).timeout
    data = JSON.parse_string(game.unit_interface())
    if not check(result.is_empty() and data.victory == winner and shown_title(panel).is_empty(),
            "A Python save made after victory did not restore its result: " + result):
        return

    result = shell.open_campaign(directory.path_join("spaceship.c7py"))
    if not check(result.is_empty(), result):
        return
    press_key(KEY_F10)
    if not check(shown_title(panel) == "Space Race" and panel.find_child("SpaceRaceArtwork", true, false) != null
            and click_caption(panel, "Launch Spaceship"),
            "The completed spaceship or original launch artwork was unavailable"):
        return
    data = JSON.parse_string(game.unit_interface())
    winner = data.victory
    if not check(shown_title(panel) == "Victory" and winner.get("kind") == "space race" and winner.human_won
            and click_caption(panel, "Keep Playing"),
            "Launching the ship did not declare the human the winner: " + game.native_status()):
        return
    if not check(round_trip(shell, winner), "The spaceship result did not survive a checkpoint"):
        return
    if not await check_map_overlays(shell, directory.path_join("map-overlays.c7py")):
        return
    print("SHARED_VICTORY PASS")
    quit()


func check_map_overlays(shell: Node, path: String) -> bool:
    var game: Node = shell.game
    var result: String = shell.open_campaign(path)
    if not check(result.is_empty(), result):
        return false
    var map: Node = game.get_node("Map")
    var units: String = game.command("units")
    var catapult := -1
    for line in units.split("\n"):
        if "Catapult" in line:
            catapult = int(line.strip_edges().trim_prefix("*").strip_edges().get_slice(" ", 0))
            break
    if not check(catapult >= 0, "The overlay fixture has no Catapult"):
        return false
    game.command("select %d" % catapult)
    game.center_on_tile(54, 52)
    await process_frame
    shell.refresh_unit_hud()
    if not check(map.victory_markers_drawn() == 1 and map.bombardment_overlay().is_empty(),
            "The normal map should show only the explored victory objective"):
        return false
    if not check(shell.unit_buttons.bombard.visible and not shell.unit_buttons.bombard.disabled,
            "The selected Catapult could not bombard"):
        return false
    shell.unit_buttons.bombard.pressed.emit()
    await process_frame
    await process_frame
    var overlay: PackedVector2Array = map.bombardment_overlay()
    if not check(overlay.size() == 9 and Vector2(56, 52) in overlay and Vector2(58, 52) not in overlay,
            "The Catapult overlay did not match its one-tile bombardment range"):
        return false
    var pointer := InputEventMouseMotion.new()
    pointer.position = map.tile_screen_position(56, 52)
    root.push_input(pointer)
    var capture := OS.get_environment("OPENCIV3_MAP_OVERLAYS_CAPTURE")
    if not capture.is_empty() and DisplayServer.get_name() != "headless":
        await RenderingServer.frame_post_draw
        if not check(root.get_texture().get_image().save_png(capture) == OK, "Could not capture map overlays"):
            return false
    press_key(KEY_ESCAPE)
    await process_frame
    if not check(not map.bombard_active() and map.bombardment_overlay().is_empty(),
            "Esc did not clear the bombardment overlay"):
        return false
    shell.set_observer_mode(true)
    game.center_on_tile(54, 52)
    await process_frame
    return check(map.victory_markers_drawn() == 2, "Observer Mode did not expose both victory objectives")


func round_trip(shell: Node, winner: Dictionary) -> bool:
    var game: Node = shell.game
    var path := "user://victory-check-%d%s" % [
        OS.get_process_id(), ".c7py" if OS.has_environment("OPENCIV3_REFERENCE_ROOT") else ".c7native",
    ]
    var saved: String = game.save_game(path)
    if not saved.begins_with("Saved "):
        return false
    var loaded: String = shell.open_campaign(path)
    DirAccess.remove_absolute(ProjectSettings.globalize_path(path))
    var data: Dictionary = JSON.parse_string(game.unit_interface())
    return loaded.is_empty() and data.victory == winner


func recorded_score(game: Node) -> String:
    var report: Dictionary = JSON.parse_string(game.victory_interface())
    for section in report.get("sections", []):
        if section[0] == "Score":
            return str(section[1][1][3])
    return ""
