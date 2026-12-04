extends SceneTree

# From C7: PYTHONPATH=. python Tests/make_riot_fixture.py /tmp/riot.c7py
# Set OPENCIV3_TEST_RIOT_SAVE to that file for either runner.
# Set OPENCIV3_TEST_GOVERNOR_SAVE to a fixture with --specialist-available.


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func run() -> void:
    root.size = Vector2i(850, 580)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    var manageable := OS.get_environment("OPENCIV3_TEST_GOVERNOR_SAVE")
    if not manageable.is_empty() and not await check_governor(shell, manageable):
        return
    var fixture := OS.get_environment("OPENCIV3_TEST_RIOT_SAVE")
    if not check(FileAccess.file_exists(fixture), "Set OPENCIV3_TEST_RIOT_SAVE to the Rome riot fixture"):
        return
    var opened: String = shell.open_campaign(fixture)
    if not check(opened.is_empty(), opened):
        return
    shell.animate_units = false
    var game: Node = shell.game
    var map: Node = game.get_node("Map")
    map.set_animations_enabled(false)
    var panel: Control = shell.native_interface
    var before: Dictionary = JSON.parse_string(game.riot_warning())
    if not check(before.get("name") == "Rome" and int(before.turn) == 0, "Rome does not predict disorder"):
        return
    var before_city: Dictionary = JSON.parse_string(game.city_interface(0))
    await process_frame
    if not check(map.map_animation_frames_loaded() == 0, "Rome appeared in disorder before End Turn"):
        return
    shell.show_production()
    await process_frame
    var costs := panel.find_child("CityCommerceCosts", true, false) as Label
    if not check(costs != null and "Maintenance 1 gold" in costs.text and "Tourism +2" in costs.text,
            "The city screen did not show upkeep and historical tourism"):
        return
    if not check(not before_city.get("disorder", true)
            and panel.find_child("CityDisorder", true, false) == null,
            "The city screen showed active disorder before the forecast riot"):
        return
    panel.close_city()
    await process_frame

    shell.next_turn_button.pressed.emit()
    await process_frame
    var portrait := panel.find_child("PopupAdvisorPortrait", true, false) as TextureRect
    var cancel := button_named(panel, "Keep Playing")
    var commit := button_named(panel, "End Turn")
    var frame := panel.find_child("Frame", true, false) as PanelContainer
    if not check(panel.visible and portrait != null and portrait.texture != null and cancel != null
            and commit != null and frame.get_global_rect().encloses(commit.get_global_rect())
            and frame.get_theme_stylebox("panel") is StyleBoxTexture,
            "The Domestic Advisor warning lacked the original portrait or usable buttons"):
        return
    var focus: Vector2 = map.tile_screen_position(int(before.x), int(before.y))
    if not check(focus.is_equal_approx(root.get_visible_rect().get_center()), "The map did not center on Rome"):
        return
    var escape := InputEventKey.new()
    escape.keycode = KEY_ESCAPE
    escape.pressed = true
    root.push_input(escape)
    await process_frame
    var canceled: Dictionary = JSON.parse_string(game.riot_warning())
    if not check(not panel.visible and canceled == before,
            "Canceling did not return to the same turn: %s (%s)" % [str(canceled), panel.visible]):
        return
    shell.next_turn_button.pressed.emit()
    var confirmation := button_named(panel, "End Turn")
    if not check(confirmation != null, "End Turn did not ask for confirmation again"):
        return
    confirmation.pressed.emit()
    await process_frame
    await process_frame
    var turn: Dictionary = JSON.parse_string(game.unit_interface())
    var after_city: Dictionary = JSON.parse_string(game.city_interface(0))
    if not check(int(turn.turn) == 1 and map.map_animation_frames_loaded() > 1
            and after_city.get("disorder", false) and int(after_city.production.useful) == 0
            and int(after_city.production.stored) == int(before_city.production.stored),
            "The committed riot must advance one turn, stop production, and render the original clip"):
        return
    if not check(int(after_city.gold) == int(before_city.gold) - int(before_city.commerce.maintenance),
            "Rome's treasury did not pay the reported upkeep during disorder"):
        return
    var extension := ".c7py" if OS.has_environment("OPENCIV3_REFERENCE_ROOT") else ".c7native"
    var path := "user://riot-check-%d%s" % [OS.get_process_id(), extension]
    var saved: String = game.save_game(path)
    if not check(saved.begins_with("Saved "), saved):
        return
    var loaded: String = shell.open_campaign(path)
    DirAccess.remove_absolute(ProjectSettings.globalize_path(path))
    if not check(loaded.is_empty(), loaded):
        return
    var reloaded: Dictionary = JSON.parse_string(game.city_interface(0))
    if not check(int(reloaded.turn) == 1 and reloaded.get("disorder", false)
            and int(reloaded.gold) == int(after_city.gold) and reloaded.production == after_city.production,
            "The saved city lost its disorder production state"):
        return
    shell.show_production()
    await process_frame
    await process_frame
    var warning := panel.find_child("CityDisorder", true, false) as Label
    frame = panel.find_child("Frame", true, false) as PanelContainer
    if not check(warning != null and warning.text == "Civil disorder"
            and frame.get_global_rect().encloses(warning.get_global_rect()),
            "The city screen lost its disorder warning after reload"):
        return
    var capture := OS.get_environment("OPENCIV3_TEST_RIOT_CAPTURE")
    if not capture.is_empty() and DisplayServer.get_name() != "headless":
        await RenderingServer.frame_post_draw
        if not check(root.get_texture().get_image().save_png(capture) == OK, "Could not capture the disorder screen"):
            return
    print("SHARED_RIOT PASS")
    shell.audio_cache.stop_stream(shell.preview_player)
    await create_timer(0.1).timeout
    quit()


func check_governor(shell: Node, path: String) -> bool:
    var opened: String = shell.open_campaign(path)
    if not check(opened.is_empty(), opened):
        return false
    var game: Node = shell.game
    game.get_node("Map").set_animations_enabled(false)
    var before: Dictionary = JSON.parse_string(game.city_interface(0))
    if not check(before.residents[0].tile != null and JSON.parse_string(game.riot_warning()).is_empty(),
            "A manageable riot should be forecast without changing jobs or opening a warning"):
        return false
    shell.next_turn_button.pressed.emit()
    await process_frame
    await process_frame
    var after: Dictionary = JSON.parse_string(game.city_interface(0))
    return check(not shell.native_interface.visible and int(after.turn) == 1 and not after.disorder
            and after.residents[0].tile == null,
            "End Turn did not prevent the manageable riot with an automatic specialist")


func button_named(panel: Node, caption: String) -> Button:
    for button in panel.find_children("*", "Button", true, false):
        if button.text == caption:
            return button
    return null
