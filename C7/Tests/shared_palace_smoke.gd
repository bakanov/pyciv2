extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func named_button(parent: Node, caption: String) -> Button:
    for button in parent.find_children("*", "Button", true, false):
        if button.text == caption:
            return button
    return null


func art_point(canvas: Control, point: Vector2) -> Vector2:
    var bounds: Rect2 = canvas.palace_bounds()
    return canvas.get_global_transform() * (bounds.position + point * (bounds.size.x / 1024.0))


func hover(canvas: Control, point: Vector2) -> void:
    var motion := InputEventMouseMotion.new()
    motion.position = art_point(canvas, point)
    motion.global_position = motion.position
    root.push_input(motion, true)
    await process_frame


func click(canvas: Control, point: Vector2) -> void:
    await hover(canvas, point)
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.button_index = MOUSE_BUTTON_LEFT
        event.pressed = pressed
        event.position = art_point(canvas, point)
        event.global_position = event.position
        root.push_input(event, true)
        await process_frame


func press_key(key: Key) -> void:
    var event := InputEventKey.new()
    event.keycode = key
    event.pressed = true
    root.push_input(event)


func run() -> void:
    root.size = Vector2i(850, 580)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    await create_timer(0.10).timeout
    shell.start_new_campaign("Rome", "Chieftain")
    await process_frame
    var palace := named_button(shell.get_node("CanvasLayer/GameHUD"), "Palace")
    if not check(palace != null, "The HUD did not offer the Palace"):
        return
    palace.pressed.emit()
    var host: Control = shell.native_interface
    var canvas := host.find_child("PalaceCanvas", true, false) as Control
    var american := host.find_child("american", true, false) as TextureButton
    var european := host.find_child("european", true, false) as TextureButton
    await process_frame
    await process_frame
    if not check(host.visible and canvas != null and american != null and european != null
            and canvas.styles().size() == 5 and american.button_pressed and american.texture_normal != null,
            "The Palace did not load five classic styles"):
        return

    await hover(canvas, Vector2(903, 395))
    if not check(canvas.preview_index() == -1, "The Palace offered a piece before its prerequisites"):
        return
    await click(canvas, Vector2(5, 530))
    await click(canvas, Vector2(285, 371))
    await hover(canvas, Vector2(5, 495))
    if not check(canvas.preview_index() == 10 and canvas.placed_count() == 2,
            "The two laid pieces or the unoccupied prerequisite did not match"):
        return
    await click(canvas, Vector2(5, 495))
    await hover(canvas, Vector2(903, 395))
    if not check(canvas.preview_index() == 1 and canvas.placed_count() == 3,
            "Placing both prerequisites did not unlock the original Palace piece"):
        return
    european.button_pressed = true
    european.pressed.emit()
    if not check(canvas.preview_index() == -1 and canvas.placed_count() == 3 and not american.button_pressed,
            "Switching styles carried the old preview over or discarded placements"):
        return
    await click(canvas, Vector2(903, 395))
    if not check(canvas.placed_count() == 4, "A new piece could not be placed in the second style"):
        return

    press_key(KEY_ESCAPE)
    await process_frame
    if not check(not host.visible, "Escape did not close the Palace"):
        return
    host.show_game_menu()
    if not check(not canvas.is_visible_in_tree() and named_button(host, "Resume Game") != null,
            "The Palace remained over the Game Menu"):
        return
    named_button(host, "Resume Game").pressed.emit()
    root.size = Vector2i(640, 480)
    await process_frame
    press_key(KEY_F9)
    await process_frame
    await process_frame
    var frame := host.palace_menu.find_child("Frame", true, false) as Control
    if not check(canvas.is_visible_in_tree() and canvas.placed_count() == 4 and european.button_pressed
            and root.get_visible_rect().encloses(frame.get_global_rect()),
            "The Palace lost its layout or placements when reopening on a smaller window"):
        return
    shell.start_menu_game()
    await process_frame
    press_key(KEY_F9)
    await process_frame
    var new_canvas := host.find_child("PalaceCanvas", true, false) as Control
    if not check(new_canvas != null and new_canvas.is_visible_in_tree() and new_canvas.placed_count() == 0,
            "A new campaign inherited the previous Palace placements"):
        return
    print("SHARED_PALACE PASS")
    quit()
