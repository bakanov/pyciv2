extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func selected(shell: Node) -> Dictionary:
    shell.game.command("select 1")
    shell.refresh_unit_hud()
    return JSON.parse_string(shell.game.unit_interface()) as Dictionary


func wait_for_motion(shell: Node, capture := "") -> bool:
    var map: Node = shell.game.get_node("Map")
    if not check(map.movement_playing() and shell.presenting_turn, "The order did not start shared map playback: " + shell.game.native_status() + "\n" + shell.game.command("units")):
        return false
    var interpolated := false
    var deadline := Time.get_ticks_msec() + 40000
    while map.movement_playing() and Time.get_ticks_msec() < deadline:
        var progress: float = map.movement_progress()
        if progress > 0.0 and progress < 1.0:
            interpolated = true
            if not capture.is_empty() and DisplayServer.get_name() != "headless":
                await RenderingServer.frame_post_draw
                root.get_texture().get_image().save_png(capture)
                capture = ""
        await process_frame
    await process_frame
    return check(interpolated and not map.movement_playing() and not shell.presenting_turn,
            "The order skipped interpolation or did not return control")


func run() -> void:
    root.size = Vector2i(850, 580)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    shell.set_preference("game", "prompt_for_research", false)
    var directory := OS.get_environment("OPENCIV3_TEST_AUTOMATION")
    var capture := OS.get_environment("OPENCIV3_AUTOMATION_CAPTURE")
    var road_sounds: Array[String] = []
    shell.game.get_node("Map").melee_sounds.connect(func(cues: Array):
        for cue in cues:
            var sample := str(cue[0]).get_file().to_lower()
            if sample.begins_with("workroad"):
                road_sounds.append(sample)
    )
    for action: String in ["automate", "explore"]:
        var worker: bool = action == "automate"
        var filename: String = "worker.c7py" if worker else "scout.c7py"
        var mission: String = "automating" if worker else "exploring"
        var opened: String = shell.open_campaign(directory.path_join(filename))
        if not check(opened.is_empty(), opened):
            return
        var before := selected(shell)
        var button: Button = shell.unit_buttons[action]
        if not check(button.visible and not button.disabled, "The action was not available for " + str(before)):
            return
        if not check(shell.unit_buttons.special.visible != worker,
                "Unit Actions visibility did not match the unit's orders"):
            return
        var details: String = shell.unit_panel.get_node("Unit/Text").text
        var stats := "0.0  ·  Moves (1/5)/1" if worker else "0.0  ·  Moves 2/2"
        if not check(details.contains(stats) and details.split("\n").size() >= 3,
                "The unit panel lost its combat stats or location: " + details):
            return
        var shortcut := InputEventKey.new()
        shortcut.physical_keycode = KEY_A if worker else KEY_E
        shortcut.pressed = true
        root.push_input(shortcut)
        if not await wait_for_motion(shell):
            return
        var moved := selected(shell)
        if not check(int(moved.turn) == int(before.turn) and bool(moved[mission]) and int(moved.moves) == 0
                and Vector2i(int(moved.x), int(moved.y)) != Vector2i(int(before.x), int(before.y)),
                "The first step or the persistent " + mission + " order was lost: " + str(moved)):
            return

        var extension := ".c7py" if OS.has_environment("OPENCIV3_REFERENCE_ROOT") else ".c7native"
        var save_path: String = "user://automation-" + action + extension
        var message: String = shell.game.save_game(save_path)
        if not check(message.begins_with("Saved "), message):
            return
        var map: Node = shell.game.get_node("Map")
        shell.game.center_on_tile(42, 48)
        map.zoom_by(1.25)
        opened = shell.open_campaign(save_path)
        if not check(opened.is_empty() and bool(selected(shell)[mission]), "The automation order failed to reload: " + opened):
            return
        var capital: Vector2 = map.tile_screen_position(54, 52)
        if not check(capital.distance_to(root.get_visible_rect().get_center()) <= 1.0 and is_equal_approx(map.camera_zoom(), 1.0),
                "Reload did not restore the opening view of the capital: " + str(capital)):
            return
        shell.commit_end_turn()
        if not check(shell.unit_buttons.special.visible != worker and shell.unit_buttons.special.disabled,
                "Unit Actions visibility changed during playback"):
            return
        var frame := capture.path_join(mission + ".png") if not capture.is_empty() else ""
        if not await wait_for_motion(shell, frame):
            return
        var continued := selected(shell)
        if not check(int(continued.turn) == 1 and bool(continued[mission])
                and Vector2i(int(continued.x), int(continued.y)) != Vector2i(int(moved.x), int(moved.y)),
                "The restored order did not continue on turn 1: " + str(continued)):
            return
        if worker:
            if not check(Vector2i(int(moved.x), int(moved.y)) == Vector2i(52, 54)
                    and Vector2i(int(continued.x), int(continued.y)) == Vector2i(54, 54),
                    "The worker did not follow its planned route after reload: " + str(continued)):
                return
            shell.commit_end_turn()
            var working := selected(shell)
            if not check(int(working.turn) == 2 and working.worker_job == "Road"
                    and Vector2i(int(working.x), int(working.y)) == Vector2i(54, 54),
                    "The automated worker did not start the planned city connection: " + str(working)):
                return
            if OS.get_environment("OPENCIV3_EXPECT_WORKER_WAV") == "1":
                for _frame in range(12):
                    await process_frame
                if not check(road_sounds == ["workroadshovelin.wav", "workroadshovelout.wav"],
                        "The automated road job did not play the original samples: " + str(road_sounds)):
                    return
            button.pressed.emit()
            var stopped := selected(shell)
            if not check(not stopped.automating and stopped.worker_job == working.worker_job,
                    "Stopping automation also canceled the improvement: " + str(stopped)):
                return
            button.pressed.emit()
            var finished := selected(shell)
            for _turn in range(8):
                if finished.fortified:
                    break
                shell.commit_end_turn()
                var deadline := Time.get_ticks_msec() + 10000
                while shell.presenting_turn and Time.get_ticks_msec() < deadline:
                    await process_frame
                finished = selected(shell)
            if not check(finished.fortified and not finished.automating and finished.worker_job.is_empty()
                    and Vector2i(int(finished.x), int(finished.y)) == Vector2i(54, 52),
                    "The worker did not finish the road and fortify in the capital: " + str(finished)):
                return
        else:
            button.pressed.emit()
            if not check(not selected(shell).exploring, "Stop Exploring left the mission active"):
                return
        print("SHARED_AUTOMATION PASS ", action, " at ", int(continued.x), ",", int(continued.y))
    quit()
