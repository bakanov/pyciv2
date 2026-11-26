extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func click_button(button: Button) -> void:
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = button.get_global_rect().get_center()
        event.global_position = event.position
        event.button_index = MOUSE_BUTTON_LEFT
        event.pressed = pressed
        Input.parse_input_event(event)
        await process_frame

func run_test() -> void:
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
    var probe := Node.new()
    probe.set_script(load("res://Tests/HumanUnitSmoke.py"))
    root.add_child(probe)
    var game: Node = load("res://PythonGame.tscn").instantiate()
    root.add_child(game)
    current_scene = game
    for frame in range(20):
        await process_frame
        if game.call("awaiting_human"):
            break
    await click_button(game.get_node("HUD/Bar/Research"))
    var dialog := game.get_node("Research") as ConfirmationDialog
    var choices := dialog.get_node("Contents/Technology") as OptionButton
    if not dialog.visible or choices.item_count == 0:
        push_error("HUMAN_RESEARCH_SMOKE: Research dialog missing choices")
        quit(1)
        return
    var target := choices.get_selected_id()
    await RenderingServer.frame_post_draw
    dialog.get_texture().get_image().save_png("res://../.tools/python-research.png")
    dialog.emit_signal("confirmed")
    if dialog.visible or not probe.call("research_selected", target):
        push_error("HUMAN_RESEARCH_SMOKE: Research selection failed")
        quit(1)
        return
    probe.call("grant_free_discovery")
    await click_button(game.get_node("HUD/Bar/EndTurn"))
    target = choices.get_selected_id()
    if not dialog.visible or dialog.ok_button_text != "Claim Discovery" or not dialog.get_node("Contents/Defer").visible:
        push_error("HUMAN_RESEARCH_SMOKE: Free discovery mode missing")
        quit(1)
        return
    dialog.emit_signal("confirmed")
    if not probe.call("discovery_claimed", target):
        push_error("HUMAN_RESEARCH_SMOKE: Free discovery not applied")
        quit(1)
        return
    dialog.hide()
    dialog.emit_signal("canceled")
    probe.call("grant_free_discovery")
    game.get_node("HUD/Bar/EndTurn").emit_signal("pressed")
    dialog.get_node("Contents/Defer").emit_signal("pressed")
    if dialog.visible or game.call("awaiting_human"):
        push_error("HUMAN_RESEARCH_SMOKE: End Turn Anyway did not end the turn")
        quit(1)
        return
    print("HUMAN_RESEARCH_SMOKE: PASS — research selection, free discovery, and ending a turn with research deferred")
    quit(0)
