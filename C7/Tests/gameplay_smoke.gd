extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func run_test() -> void:
    assert(not ClassDB.class_exists("CSharpScript"))
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
    var save_probe := Node.new()
    save_probe.set_script(load("res://Tests/SaveGameSmoke.py"))
    root.add_child(save_probe)
    var game: Node = load("res://PythonGame.tscn").instantiate()
    root.add_child(game)
    current_scene = game
    for frame in range(20):
        await process_frame
        if game.call("awaiting_human"):
            break
    if not game.call("awaiting_human"):
        push_error("GAMEPLAY_SMOKE: initial human turn missing")
        quit(1)
        return
    if "--capture" in OS.get_cmdline_user_args():
        await RenderingServer.frame_post_draw
        root.get_texture().get_image().save_png("res://../.tools/python-gameplay.png")
    if not save_probe.call("check_autosave", 0):
        push_error("GAMEPLAY_SMOKE: initial autosave missing or invalid")
        quit(1)
        return
    print("GAMEPLAY_SMOKE: initial autosave validated")
    if "--capture-only" in OS.get_cmdline_user_args():
        print("GAMEPLAY_SMOKE: PASS — initial Python gameplay view")
        quit(0)
        return
    game.get_node("HUD/Bar/EndTurn").emit_signal("pressed")
    if game.get_node("Research").visible:
        game.get_node("Research/Contents/Defer").emit_signal("pressed")
    for frame in range(600):
        await process_frame
        var trade := game.get_node("Trade") as ConfirmationDialog
        if trade.visible:
            trade.hide()
            trade.emit_signal("canceled")
        if game.call("has_failed"):
            push_error("GAMEPLAY_SMOKE: " + game.get_node("Notice").dialog_text)
            quit(1)
            return
        if game.call("turn_number") == 1 and game.call("awaiting_human"):
            if not save_probe.call("check_autosave", 1):
                push_error("GAMEPLAY_SMOKE: next-turn autosave missing or invalid")
                quit(1)
                return
            game.get_node("HUD/Bar/Menu").emit_signal("pressed")
            var report_button := game.get_node("GameMenu/Contents/TurnReport") as Button
            report_button.emit_signal("pressed")
            var report := game.get_node("TurnReport") as AcceptDialog
            var report_text: String = report.get_node("Scroll/Report").text
            if report_button.disabled or not report.visible or not "Treasury change" in report_text:
                push_error("GAMEPLAY_SMOKE: turn report missing")
                quit(1)
                return
            report.hide()
            print("GAMEPLAY_SMOKE: PASS — full Python round, turn report, and initial and next-turn autosaves")
            if "--capture" in OS.get_cmdline_user_args():
                await RenderingServer.frame_post_draw
                root.get_texture().get_image().save_png("res://../.tools/python-gameplay-round.png")
            game.queue_free()
            fixture.queue_free()
            await process_frame
            quit(0)
            return
    push_error("GAMEPLAY_SMOKE: next human turn missing")
    quit(1)
