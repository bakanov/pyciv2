extends SceneTree

func _initialize() -> void:
    run.call_deferred()

func check(condition: bool, message: String) -> bool:
    if condition:
        return true
    push_error(message)
    quit(1)
    return false

func run() -> void:
    root.size = Vector2i(1152, 768)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    shell.start_new_campaign("Rome", "Chieftain")
    var game: Node = shell.game
    var map: Node = game.get_node("Map")
    var archer := -1
    for _turn in range(14):
        for line in game.command("units").split("\n"):
            if "Archer" in line and "HP" in line:
                archer = int(line.trim_prefix("*").strip_edges().get_slice(" ", 0))
                break
        if archer >= 0:
            break
        var result: String = game.command("end")
        if not check(not result.begins_with("Native command error"), result):
            return
    if not check(archer >= 0, "Archer was never trained"):
        return
    game.command("select %d" % archer)
    var barbarian: String = game.debug_move_barbarian(56, 52)
    if not check(barbarian.is_valid_int(), barbarian):
        return
    game.refresh_display()
    await process_frame
    await process_frame
    game.map_clicked(56, 52, 2)
    if not check(map.melee_round() == 1, "Combat did not start: " + game.native_status()):
        return
    var context: Dictionary = JSON.parse_string(game.map_context_data(56, 52))
    if not check(context.get("foreign_units", [null]).is_empty(),
            "The defeated defender still occupies the target tile"):
        return
    var recordings: Array[String] = []
    var cue_frames := {}
    map.melee_sounds.connect(func(cues: Array):
        for cue in cues:
            var sample: String = cue[0].get_file()
            recordings.append(sample)
            if not cue_frames.has(sample):
                cue_frames[sample] = Engine.get_process_frames()
    )
    var timer := create_timer(10.0)
    var latest_round := 1
    var saw_ending := false
    var audible_effects := 0
    while map.movement_playing() and timer.time_left > 0.0:
        var round: int = map.melee_round()
        if round > latest_round:
            latest_round = round
        if round == -1 and not saw_ending:
            saw_ending = true
            for player in shell.get_node("CombatAudio").get_children():
                if player is AudioStreamPlayer and player.stream is AudioStreamWAV and player.playing:
                    audible_effects += 1
        await process_frame
    if not check(not map.movement_playing() and saw_ending and latest_round > 1, "Combat rounds or ending missing"):
        return
    if OS.has_environment("OPENCIV3_EXPECT_COMBAT_WAV"):
        if not check(audible_effects >= 2, "Godot did not play the original ending effects"):
            return
        var onset: int = cue_frames.get("ArcherAttackCreek.wav", -1)
        var twang: int = cue_frames.get("ArcherAttackBowTwang.wav", -1)
        if not check(onset >= 0 and twang > onset and recordings.count("ArcherAttackBowTwang.wav") >= 2,
                "The attack sound was not paced across both rounds: " + str(recordings)):
            return
    map.finish_movement()
    var audio_cleanup_until := Time.get_ticks_msec() + 150
    while Time.get_ticks_msec() < audio_cleanup_until:
        await process_frame
    print("SHARED_MELEE PASS rounds=", latest_round, " wav effects=", recordings.size())
    quit()
