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
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    shell.start_new_campaign("Rome", "Chieftain")
    var game: Node = shell.game
    var map: Node = game.get_node("Map")
    game.center_on_tile(54, 52)
    shell.end_turn()
    if not check("Turn 1" in game.native_status(), "Fixed campaign did not reach turn 1"):
        return
    var barbarian: String = game.debug_move_barbarian(58, 52)
    if not check(barbarian.is_valid_int(), "Could not place the barbarian fixture: " + barbarian):
        return
    game.refresh_display()
    var footsteps: Array[String] = []
    map.melee_sounds.connect(func(cues: Array):
        for cue in cues:
            var sample: String = cue[0].get_file()
            if "RunFoot" in sample:
                footsteps.append(sample)
    )
    shell.end_turn()
    if not check("Turn 2" in game.native_status() and map.turn_movements_playing() > 0,
            "The committed barbarian movement did not start a Godot tween"):
        return
    if not check(not map.movement_playing(), "Foreign movement blocked player orders"):
        return
    var output := OS.get_environment("OPENCIV3_FOREIGN_MOVE_CHECK")
    if not output.is_empty() and DisplayServer.get_name() != "headless":
        await RenderingServer.frame_post_draw
        root.get_texture().get_image().save_png(output)
    await create_timer(2.0).timeout
    if not check(map.turn_movements_playing() == 0, "Godot did not finish foreign movement"):
        return
    if OS.has_environment("OPENCIV3_EXPECT_MOVEMENT_WAV"):
        if not check(footsteps.has("WarriorRunFoot1.wav") and footsteps.has("WarriorRunFoot2.wav"),
                "Foreign movement did not play the barbarian's footsteps: " + str(footsteps)):
            return
    print("SHARED_TURN_MOVEMENT PASS")
    quit()
