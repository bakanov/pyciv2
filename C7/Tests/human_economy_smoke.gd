extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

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
    var button := game.get_node("HUD/Bar/Economy") as Button
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = button.get_global_rect().get_center()
        event.global_position = event.position
        event.button_index = MOUSE_BUTTON_LEFT
        event.pressed = pressed
        Input.parse_input_event(event)
        await process_frame
    var dialog := game.get_node("Economy") as ConfirmationDialog
    if not dialog.visible:
        push_error("HUMAN_ECONOMY_SMOKE: Economy button did not open dialog")
        quit(1)
        return
    var science := dialog.get_node("Contents/Science") as OptionButton
    var luxury := dialog.get_node("Contents/Luxury") as OptionButton
    var before: String = dialog.get_node("Contents/Forecast").text
    science.select(10)
    luxury.select(1)
    luxury.emit_signal("item_selected", 1)
    if not dialog.get_ok_button().disabled:
        push_error("HUMAN_ECONOMY_SMOKE: Excess spending is not blocked")
        quit(1)
        return
    science.select(6)
    luxury.select(3)
    luxury.emit_signal("item_selected", 3)
    if dialog.get_ok_button().disabled or dialog.get_node("Contents/Taxes").text != "Taxes: 10%":
        push_error("HUMAN_ECONOMY_SMOKE: Tax remainder incorrect")
        quit(1)
        return
    dialog.emit_signal("confirmed")
    await process_frame
    if not probe.call("spending_matches", 6, 3) or dialog.get_node("Contents/Forecast").text == before:
        push_error("HUMAN_ECONOMY_SMOKE: Spending or forecast did not update")
        quit(1)
        return
    await RenderingServer.frame_post_draw
    dialog.get_texture().get_image().save_png("res://../.tools/python-economy.png")
    print("HUMAN_ECONOMY_SMOKE: PASS — mouse-opened economy, spending limits, tax remainder, forecast, and state validation")
    quit(0)
