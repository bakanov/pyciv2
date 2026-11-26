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
    var location: Vector2 = probe.call("human_city")
    var hurry_cost: int = probe.call("prepare_hurry")
    var game: Node = load("res://PythonGame.tscn").instantiate()
    root.add_child(game)
    current_scene = game
    for frame in range(20):
        await process_frame
        if game.call("awaiting_human"):
            break
    var position: Vector2 = game.get_node("Map").call("tile_screen_position", int(location.x), int(location.y))
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = position
        event.global_position = position
        event.button_index = MOUSE_BUTTON_LEFT
        event.double_click = pressed
        event.pressed = pressed
        Input.parse_input_event(event)
        await process_frame
    var dialog := game.get_node("City") as ConfirmationDialog
    if not dialog.visible or dialog.title != "Roma":
        push_error("HUMAN_CITY_SMOKE: Double-click did not open Roma")
        quit(1)
        return
    dialog.get_node("Contents/Hurry").emit_signal("pressed")
    var hurry := game.get_node("City/Hurry") as ConfirmationDialog
    if not hurry.visible or not str(hurry_cost) in hurry.dialog_text:
        push_error("HUMAN_CITY_SMOKE: Hurry quote did not open")
        quit(1)
        return
    hurry.hide()
    hurry.emit_signal("canceled")
    dialog.get_node("Contents/Hurry").emit_signal("pressed")
    hurry.hide()
    hurry.emit_signal("confirmed")
    await process_frame
    if not probe.call("check_hurry"):
        push_error("HUMAN_CITY_SMOKE: Hurry did not charge quoted gold and fill shields")
        quit(1)
        return
    var assignments := dialog.get_node("Contents/Assignment") as OptionButton
    assignments.select(0)
    dialog.get_node("Contents/Assign").emit_signal("pressed")
    await process_frame
    if not probe.call("city_has_specialist"):
        push_error("HUMAN_CITY_SMOKE: Citizen assignment did not apply")
        quit(1)
        return
    var choices := dialog.get_node("Contents/Production") as OptionButton
    var wealth := -1
    for index in range(choices.item_count):
        if choices.get_item_text(index).begins_with("Wealth ·"):
            wealth = index
    if wealth < 0 or choices.item_count < 2:
        push_error("HUMAN_CITY_SMOKE: Production choices missing")
        quit(1)
        return
    choices.select(wealth)
    await RenderingServer.frame_post_draw
    dialog.get_texture().get_image().save_png("res://../.tools/python-city-production.png")
    dialog.emit_signal("confirmed")
    await process_frame
    if dialog.visible or not probe.call("city_makes_wealth"):
        push_error("HUMAN_CITY_SMOKE: Wealth selection did not apply")
        quit(1)
        return
    if not "Wealth" in game.get_node("Map").call("city_label_text", 0):
        push_error("HUMAN_CITY_SMOKE: City label did not refresh")
        quit(1)
        return
    game.call("open_city", int(location.x), int(location.y))
    dialog.get_node("Contents/Abandon").emit_signal("pressed")
    var abandon := dialog.get_node("Abandon") as ConfirmationDialog
    if not abandon.visible or not "Roma" in abandon.dialog_text:
        push_error("HUMAN_CITY_SMOKE: Abandon confirmation did not open")
        quit(1)
        return
    abandon.hide()
    abandon.emit_signal("confirmed")
    if dialog.visible or not probe.call("city_abandoned"):
        push_error("HUMAN_CITY_SMOKE: Abandon did not remove city and leave ruins")
        quit(1)
        return
    print("HUMAN_CITY_SMOKE: PASS — opening, hurry, citizen assignment, production, and city abandonment")
    quit(0)
