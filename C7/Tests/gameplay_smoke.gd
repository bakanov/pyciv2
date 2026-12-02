extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func map_mouse(point: Vector2, button: MouseButton, pressed: bool) -> void:
    var event := InputEventMouseButton.new()
    event.position = point
    event.global_position = point
    event.button_index = button
    event.button_mask = MOUSE_BUTTON_MASK_LEFT if button == MOUSE_BUTTON_LEFT and pressed else 0
    event.pressed = pressed
    root.push_input(event, true)

func camera_key(key: Key) -> void:
    for pressed in [true, false]:
        var event := InputEventKey.new()
        event.keycode = key
        event.physical_keycode = key
        event.pressed = pressed
        root.push_input(event, true)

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
    var minimap := game.get_node("HUD/MiniMap") as Control
    if DisplayServer.get_name() != "headless":
        await RenderingServer.frame_post_draw
        var screen := root.get_texture().get_image()
        var region := screen.get_region(Rect2i(minimap.get_global_rect()))
        var water := 0
        var unexplored := 0
        for y in range(2, region.get_height(), 4):
            for x in range(2, region.get_width(), 4):
                var pixel := region.get_pixel(x, y)
                if pixel.b > pixel.r and pixel.b > pixel.g:
                    water += 1
                elif pixel == Color.BLACK:
                    unexplored += 1
        if water == 0 or unexplored == 0:
            push_error("GAMEPLAY_SMOKE: minimap did not render water and unexplored areas")
            quit(1)
            return
        if "--capture" in OS.get_cmdline_user_args():
            screen.save_png("res://../.tools/python-gameplay.png")
    var map := game.get_node("Map")
    var before: Rect2 = map.call("minimap_view")
    var mini_origin := minimap.get_global_rect().position
    var mini_start := mini_origin + minimap.size * Vector2(0.78, 0.62)
    map_mouse(mini_start, MOUSE_BUTTON_LEFT, true)
    if before == map.call("minimap_view"):
        push_error("GAMEPLAY_SMOKE: clicking the minimap did not move the camera")
        quit(1)
        return
    before = map.call("minimap_view")
    var mini_drag := InputEventMouseMotion.new()
    mini_drag.position = mini_origin + minimap.size * Vector2(0.66, 0.57)
    mini_drag.button_mask = MOUSE_BUTTON_MASK_LEFT
    root.push_input(mini_drag, true)
    map_mouse(mini_drag.position, MOUSE_BUTTON_LEFT, false)
    assert(before != map.call("minimap_view"))
    var point := Vector2(root.size) * Vector2(0.47, 0.41)
    var anchor: Vector2 = map.call("tile_at_screen", point.x, point.y)
    before = map.call("minimap_view")
    map_mouse(point, MOUSE_BUTTON_WHEEL_UP, true)
    var zoomed: Rect2 = map.call("minimap_view")
    assert(zoomed.size.x < before.size.x and map.call("tile_at_screen", point.x, point.y) == anchor)
    map_mouse(point, MOUSE_BUTTON_WHEEL_DOWN, true)
    var pinch := InputEventMagnifyGesture.new()
    pinch.position = point
    pinch.factor = 1.1
    root.push_input(pinch, true)
    assert(map.call("minimap_view").is_equal_approx(zoomed))
    map_mouse(point, MOUSE_BUTTON_WHEEL_DOWN, true)
    var selected: int = game.call("selected_unit")
    before = map.call("minimap_view")
    map_mouse(point, MOUSE_BUTTON_LEFT, true)
    var drag := InputEventMouseMotion.new()
    drag.position = point + Vector2(37, 25)
    drag.button_mask = MOUSE_BUTTON_MASK_LEFT
    root.push_input(drag, true)
    map_mouse(drag.position, MOUSE_BUTTON_LEFT, false)
    assert(before != map.call("minimap_view") and game.call("selected_unit") == selected)
    before = map.call("minimap_view")
    camera_key(KEY_C)
    assert(before != map.call("minimap_view"))
    camera_key(KEY_H)
    var capital: Rect2 = map.call("minimap_view")
    map.call("pan", 80.0, 60.0)
    camera_key(KEY_H)
    assert(capital == map.call("minimap_view"))
    if not save_probe.call("check_autosave", 0):
        push_error("GAMEPLAY_SMOKE: initial autosave missing or invalid")
        quit(1)
        return
    print("GAMEPLAY_SMOKE: initial autosave validated")
    if "--capture-only" in OS.get_cmdline_user_args():
        print("GAMEPLAY_SMOKE: PASS — minimap, dragging, mouse-wheel zoom, and camera shortcuts")
        quit(0)
        return
    game.get_node("HUD/Bar/EndTurn").emit_signal("pressed")
    var riot := game.get_node("CityRiotWarning") as ConfirmationDialog
    if riot.visible:
        riot.get_ok_button().emit_signal("pressed")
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
