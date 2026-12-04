extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func point_at(point: Vector2) -> void:
    var motion := InputEventMouseMotion.new()
    motion.position = point
    motion.global_position = point
    root.push_input(motion)


func click_at(point: Vector2, button: MouseButton) -> void:
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = point
        event.global_position = point
        event.button_index = button
        event.pressed = pressed
        root.push_input(event)
        await process_frame


func press_direction(key: Key) -> void:
    var direction := InputEventKey.new()
    direction.physical_keycode = key
    direction.pressed = true
    root.push_input(direction)


func check_automatic_targeting(shell: Node) -> bool:
    var error: String = shell.start_new_campaign("Rome", "Chieftain")
    if not check(error.is_empty(), error):
        return false
    shell.native_interface.hide()
    var game: Node = shell.game
    var map: Node = game.get_node("Map")
    game.center_on_tile(54, 52)
    await process_frame
    shell.refresh_unit_hud()
    var unit: Dictionary = JSON.parse_string(game.unit_interface())
    if not check(unit.get("can_go_to", false) and map.route_active() and shell.unit_buttons.goto.button_pressed,
            "The automatically selected unit did not start in Go To"):
        return false

    var before: String = game.command("units")
    var origin: Vector2 = map.tile_screen_position(54, 52)
    await click_at(origin, MOUSE_BUTTON_RIGHT)
    await create_timer(0.08).timeout
    if not check(not map.route_active() and not shell.unit_buttons.goto.button_pressed
            and game.command("units") == before, "Right-click did not leave the same unit out of Go To"):
        return false
    await click_at(origin, MOUSE_BUTTON_LEFT)
    if not check(map.route_active() and shell.unit_buttons.goto.button_pressed,
            "Reselecting a unit manually did not reactivate Go To"):
        return false
    await click_at(origin, MOUSE_BUTTON_LEFT)
    if not check(map.route_active() and game.command("units") == before,
            "Clicking an owned stack in Go To issued a move"):
        return false

    var press := InputEventMouseButton.new()
    press.button_index = MOUSE_BUTTON_LEFT
    press.position = origin
    press.pressed = true
    root.push_input(press, true)
    point_at(origin + Vector2(40, 0))
    var release := InputEventMouseButton.new()
    release.button_index = MOUSE_BUTTON_LEFT
    release.position = origin + Vector2(40, 0)
    root.push_input(release, true)
    await process_frame
    return check(map.route_active() and game.command("units") == before
            and not map.tile_screen_position(54, 52).is_equal_approx(origin),
            "Dragging during Go To issued a move or failed to pan")


func check_keyboard_step(shell: Node) -> bool:
    var error: String = shell.start_new_campaign("Rome", "Chieftain")
    if not check(error.is_empty(), error):
        return false
    var game: Node = shell.game
    var map: Node = game.get_node("Map")
    game.command("select 1")
    game.center_on_tile(54, 52)
    await process_frame
    shell.refresh_unit_hud()
    var start: Vector2 = map.tile_screen_position(54, 52)
    shell.open_map_context(54, 52, start, false, false)
    if not check(shell.map_context.menu.visible, "Could not open the tile menu"):
        return false
    press_direction(KEY_KP_4)
    if not check(not map.movement_playing(), "A direction key moved the unit while its tile menu was open"):
        return false
    shell.map_context.menu.hide()
    await process_frame
    if not check(map.route_active(), "The selected worker did not automatically enter Go To"):
        return false
    shell.unit_buttons.goto.grab_focus()
    press_direction(KEY_KP_4)
    if not check(map.movement_playing() and not map.route_active(),
            "Keypad 4 did not replace Go To with one animated step"):
        return false
    map.finish_movement()
    var tile: Dictionary = JSON.parse_string(game.map_context_data(52, 52))
    if not check(tile.get("units", []).any(func(unit): return int(unit.id) == 1)
            and map.tile_screen_position(54, 52).is_equal_approx(start),
            "The worker did not move one tile west without panning"):
        return false

    var extension := ".c7py" if OS.has_environment("OPENCIV3_REFERENCE_ROOT") else ".c7native"
    var saved := "user://keyboard-step-%d%s" % [OS.get_process_id(), extension]
    if not check(game.save_game(saved).begins_with("Saved "), "Could not save the keyboard step"):
        return false
    error = shell.open_campaign(saved)
    DirAccess.remove_absolute(ProjectSettings.globalize_path(saved))
    tile = JSON.parse_string(game.map_context_data(52, 52))
    if not check(error.is_empty() and tile.get("units", []).any(func(unit): return int(unit.id) == 1),
            "The keyboard step did not survive reload: " + error):
        return false

    shell.set_observer_mode(true)
    start = map.tile_screen_position(54, 52)
    var before: String = game.command("units")
    press_direction(KEY_RIGHT)
    await process_frame
    return check(not map.tile_screen_position(54, 52).is_equal_approx(start)
            and game.command("units") == before,
            "The arrow key did not pan in Observer Mode")


func run() -> void:
    if DisplayServer.get_name() == "headless":
        root.size = Vector2i(1152, 768)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    shell.start_new_campaign("Rome", "Chieftain")
    await create_timer(0.15).timeout
    var game: Node = shell.game
    var map := game.get_node("Map")
    game.command("select 1")
    await create_timer(0.15).timeout
    var worker: Variant = JSON.parse_string(game.unit_interface())
    if not check(worker is Dictionary and int(worker.get("x", -1)) == 54 and int(worker.get("y", -1)) == 52,
            "Unexpected starting unit location: " + str(worker)):
        return
    var before: String = game.command("units")
    var target := root.get_visible_rect().get_center() + Vector2(-128, 64) # Tile (52, 54).
    point_at(target)
    await process_frame
    await process_frame
    if not check(map.route_active() and "Click to move" in map.route_hint(), map.route_hint()):
        return
    await create_timer(0.12).timeout
    var preview := OS.get_environment("OPENCIV3_ROUTE_CHECK")
    if not preview.is_empty():
        await RenderingServer.frame_post_draw
        root.get_texture().get_image().save_png(preview)
    await click_at(target, MOUSE_BUTTON_RIGHT)
    if not check(not map.route_active() and game.command("units") == before,
            "Preview or cancellation changed the unit roster"):
        return
    if not check(not shell.map_context.menu.visible and not shell.map_context.terrain_info.visible,
            "The release that canceled a route opened map inspection"):
        return
    var go := InputEventKey.new()
    go.keycode = KEY_G
    go.pressed = true
    root.push_input(go)
    point_at(target)
    await process_frame
    if not check(map.route_active(), "G did not enter preview mode"):
        return
    var footsteps := {}
    var played_footstep := [false]
    map.melee_sounds.connect(func(cues: Array):
        for cue in cues:
            var sample: String = cue[0].get_file()
            if sample.begins_with("WorkRunFoot"):
                footsteps[sample] = Engine.get_process_frames()
                for player in shell.get_node("CombatAudio").get_children():
                    if player is AudioStreamPlayer and player.stream is AudioStreamWAV and player.playing:
                        played_footstep[0] = true
    )
    await click_at(target, MOUSE_BUTTON_LEFT)
    if not check(map.movement_playing(), "The committed move did not start its animation"):
        return
    await process_frame
    var progress: float = map.movement_progress()
    if not check(progress > 0.0 and progress < 1.0, "Movement did not interpolate between tiles"):
        return
    var movement := OS.get_environment("OPENCIV3_MOVE_CHECK")
    if not movement.is_empty():
        await RenderingServer.frame_post_draw
        root.get_texture().get_image().save_png(movement)
    var deadline := Time.get_ticks_msec() + 2000
    while map.movement_playing() and Time.get_ticks_msec() < deadline:
        await process_frame
    if not check(not map.movement_playing(), "Movement animation did not settle"):
        return
    if OS.has_environment("OPENCIV3_EXPECT_MOVEMENT_WAV"):
        await create_timer(0.35).timeout
        var first: int = footsteps.get("WorkRunFoot1.wav", -1)
        var second: int = footsteps.get("WorkRunFoot2.wav", -1)
        if not check(first >= 0 and second > first and played_footstep[0],
                "The worker's original footsteps did not play in order: " + str(footsteps)):
            return
        footsteps.clear()
    var after: String = game.command("units")
    if not check(not map.route_active() and after != before, "Left click did not commit the route"):
        return
    shell.commit_end_turn()
    if not check(map.movement_playing() and shell.presenting_turn and shell.next_turn_button.disabled,
            "The resumed route did not start shared map playback"):
        return
    var playback_deadline := Time.get_ticks_msec() + 10000
    var saw_resumed_step := false
    while map.movement_playing() and Time.get_ticks_msec() < playback_deadline:
        var resumed_progress: float = map.movement_progress()
        if not saw_resumed_step and resumed_progress > 0.0 and resumed_progress < 1.0:
            saw_resumed_step = true
            if not movement.is_empty() and DisplayServer.get_name() != "headless":
                await RenderingServer.frame_post_draw
                root.get_texture().get_image().save_png(movement.get_basename() + "-resumed.png")
        await process_frame
    await process_frame
    if not check(saw_resumed_step and not map.movement_playing() and not shell.presenting_turn,
            "The resumed route skipped interpolation or did not return control"):
        return
    if OS.has_environment("OPENCIV3_EXPECT_MOVEMENT_WAV"):
        await create_timer(0.35).timeout
        if not check(footsteps.has("WorkRunFoot2.wav"), "The resumed route did not play its original footsteps"):
            return
    var arrived: String = game.command("units")
    var found := false
    for line in arrived.split("\n"):
        if "Worker" in line and "52, 54" in line:
            found = true
            break
    if not check(found, "Unfinished route did not resume next turn: " + arrived):
        return
    if not await check_automatic_targeting(shell) or not await check_keyboard_step(shell):
        return
    print("SHARED_ROUTE PASS")
    quit()
