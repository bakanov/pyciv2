extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func click(window: Window, target: Control) -> void:
    var center := Vector2(window.position) + target.get_global_rect().get_center()
    var motion := InputEventMouseMotion.new()
    motion.position = center
    root.push_input(motion, true)
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = center
        event.global_position = center
        event.button_index = MOUSE_BUTTON_LEFT
        event.pressed = pressed
        root.push_input(event, true)
        await process_frame

func wait_for_notice(dialog: AcceptDialog) -> void:
    for frame in range(120):
        if dialog.visible:
            return
        await process_frame
    push_error("MILITARY_NOTICE_SMOKE: dialog did not appear")
    quit(1)

func run_test() -> void:
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
    fixture.call("enable_unit_animations")
    var probe := Node.new()
    probe.set_script(load("res://Tests/MilitaryNoticeSmoke.py"))
    root.add_child(probe)
    var step: Vector2 = probe.call("prepare")
    change_scene_to_file("res://PythonGame.tscn")
    for frame in range(30):
        await process_frame
        if current_scene != null and current_scene.call("awaiting_human"):
            break
    var game := current_scene
    assert(game.call("awaiting_human"))
    var dialog := game.get_node("MilitaryNotice") as AcceptDialog
    var portrait := dialog.get_node("Contents/Portrait") as TextureRect
    var message := dialog.get_node("Contents/Message") as Label
    var acknowledge := dialog.get_node("Contents/Acknowledge") as TextureButton

    var attacker: int = game.call("selected_unit")
    var map := game.get_node("Map")
    game.call("step_unit", int(step.x), int(step.y))
    for frame in range(120):
        if map.call("unit_playback_action", attacker) == "VICTORY" and map.call("animation_frame", attacker) >= 0:
            break
        await process_frame
    assert(map.call("unit_playback_action", attacker) == "VICTORY" and map.call("animation_frame", attacker) >= 0)
    assert(not dialog.visible)
    await wait_for_notice(dialog)
    assert(dialog.visible and "25 gold" in message.text and "camp" in message.text)
    assert(probe.call("matches_portrait", portrait.texture, "Happy"))
    assert(dialog.get_node("Contents/Background").texture.get_size() == Vector2(183, 132))
    assert(acknowledge.texture_normal != null)
    await click(dialog, acknowledge)
    assert(not dialog.visible)

    game.get_node("HUD/Bar/EndTurn").emit_signal("pressed")
    var riot := game.get_node("CityRiotWarning") as ConfirmationDialog
    if riot.visible:
        riot.get_ok_button().emit_signal("pressed")
    await wait_for_notice(dialog)
    assert(dialog.visible and "Roma" in message.text and "25 gold" in message.text)
    assert(probe.call("matches_portrait", portrait.texture, "Angry"))
    assert(probe.call("fixed_raid_results"))
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-military-raid.png")
    for frame in range(10):
        await process_frame
    assert(dialog.visible and game.call("turn_number") == 1 and not game.call("awaiting_human"))
    await click(dialog, acknowledge)
    await wait_for_notice(dialog)
    assert(dialog.visible and "Roma" in message.text and "18 gold" in message.text)
    assert(game.call("turn_number") == 1)
    dialog.close_requested.emit()
    for frame in range(180):
        await process_frame
        if game.call("awaiting_human"):
            break
    assert(not dialog.visible and game.call("awaiting_human") and game.call("turn_number") == 2)
    game.get_node("HUD/Bar/Menu").emit_signal("pressed")
    game.get_node("GameMenu/Contents/TurnReport").emit_signal("pressed")
    var report := game.get_node("TurnReport") as AcceptDialog
    var text: String = report.get_node("Scroll/Report").text
    assert(report.visible and "took 25 gold" in text and "took 18 gold" in text)
    report.hide()

    step = probe.call("prepare_enemy_attack")
    game.call("step_unit", int(step.x), int(step.y))
    await wait_for_notice(dialog)
    assert(dialog.visible and "Carthage has been defeated" in message.text)
    assert(probe.call("matches_portrait", portrait.texture, "Happy"))
    await click(dialog, acknowledge)

    var peaceful: String = probe.call("defeat_peaceful_civilization")
    await wait_for_notice(dialog)
    assert(dialog.visible and peaceful + " has been defeated" in message.text)
    assert(probe.call("matches_portrait", portrait.texture, "Sad"))
    await click(dialog, acknowledge)
    assert(not dialog.visible and game.call("awaiting_human"))
    print("MILITARY_NOTICE_SMOKE: PASS — camp victory animation, original portraits, ordered raid alerts, and both defeat moods")
    quit(0)
