extends SceneTree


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
    var fixture := OS.get_environment("OPENCIV3_TEST_TURN_COMBAT_SAVE")
    if not check(FileAccess.file_exists(fixture), "Set OPENCIV3_TEST_TURN_COMBAT_SAVE"):
        return
    var opened: String = shell.open_campaign(fixture)
    if not check(opened.is_empty(), opened):
        return
    shell.set_preference("game", "prompt_for_research", false)
    shell.set_unit_animations(true)
    var game: Node = shell.game
    var map: Node = game.get_node("Map")
    var ready := JSON.parse_string(game.unit_interface()) as Dictionary
    if not check(int(ready.turn) == 1 and "Field Guard" in game.command("units"),
            "The turn combat fixture is missing its defender"):
        return

    game.center_on_tile(20, 20)
    await process_frame
    if not check(not root.get_visible_rect().has_point(map.tile_screen_position(58, 54)),
            "The attacker was already on screen before End Turn"):
        return
    var sample_names: Array[String] = []
    map.melee_sounds.connect(func(cues: Array):
        for cue in cues:
            sample_names.append(str(cue[0]).get_file())
    )
    shell.next_turn_button.pressed.emit()
    if not check(map.movement_playing() and shell.presenting_turn and shell.next_turn_button.disabled
            and not shell.unit_panel.get_node("Unit").visible,
            "The turn HUD exposed the next turn during battle playback: " + game.native_status()):
        return

    var latest_round := 0
    var saw_ending := false
    var moved_camera := false
    var deadline := Time.get_ticks_msec() + 40000
    var capture := OS.get_environment("OPENCIV3_TURN_COMBAT_CAPTURE")
    while map.movement_playing() and Time.get_ticks_msec() < deadline:
        var round: int = map.melee_round()
        latest_round = maxi(latest_round, round)
        saw_ending = saw_ending or round == -1
        moved_camera = moved_camera or root.get_visible_rect().has_point(map.tile_screen_position(58, 54))
        if round >= 2 and not capture.is_empty() and DisplayServer.get_name() != "headless":
            await RenderingServer.frame_post_draw
            root.get_texture().get_image().save_png(capture)
            capture = ""
        await process_frame
    if not check(not map.movement_playing() and moved_camera and saw_ending and latest_round > 1,
            "The camera, attack rounds, or ending was missing: camera=%s rounds=%d ending=%s" %
            [str(moved_camera), latest_round, str(saw_ending)]):
        return
    await process_frame
    var next := JSON.parse_string(game.unit_interface()) as Dictionary
    var target := JSON.parse_string(game.map_context_data(56, 54)) as Dictionary
    var origin := JSON.parse_string(game.map_context_data(58, 54)) as Dictionary
    var friendly: Array = target.get("units", [])
    var foreign: Array = target.get("foreign_units", [])
    var surviving: Array = friendly + foreign
    if not check(int(next.turn) == 2 and next.active and not shell.presenting_turn
            and not shell.next_turn_button.disabled and surviving.size() == 1
            and surviving[0].name == "Longbowman" and int(surviving[0].hp) > 0
            and origin.get("foreign_units", []).is_empty(),
            "Turn 2 should return control with only the Longbowman on the contested tile: " + str(target)):
        return
    if OS.has_environment("OPENCIV3_EXPECT_COMBAT_WAV"):
        if not check(not sample_names.is_empty(), "The shared renderer emitted no original combat audio"):
            return
    map.finish_movement()
    await create_timer(0.10).timeout
    print("SHARED_TURN_COMBAT PASS rounds=", latest_round, " wav effects=", sample_names.size(),
            " survivor=", surviving[0].name)
    quit()
