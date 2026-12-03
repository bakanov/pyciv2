extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func run() -> void:
    if DisplayServer.get_name() == "headless":
        root.size = Vector2i(850, 540)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var menu: Node = current_scene.native_menu
    var menu_button: Button = menu.get_node("%MainMenuContainer/Credits")
    menu_button.pressed.emit()
    await process_frame
    var screen: Control = menu.get_node("CreditsScreen")
    var label: RichTextLabel = screen.get_node("%CreditsLabel")
    var scroll: ScrollContainer = screen.get_node("%CreditsScroll")
    var back: Button = screen.get_node("%Back")
    if not check(not menu.get_node("Control").visible and screen.get_node("%Background").texture != null,
            "The credits did not replace the menu with artwork"):
        return
    if not check(label.text.contains("OpenCiv3 contributors")
            and label.text.contains("[b]Notices for OpenCiv3[/b]")
            and label.text.contains("[url=https://www.openciv3.org]www.openciv3.org[/url]"),
            "The credits lost contributor names, notices, or formatted links"):
        return
    if not check(screen.get_global_rect().encloses(back.get_global_rect())
            and screen.get_global_rect().encloses(scroll.get_global_rect()),
            "Credits controls went outside the screen"):
        return
    var before := scroll.scroll_vertical
    await create_timer(0.6).timeout
    if not check(scroll.scroll_vertical > before, "The credits did not auto-scroll"):
        return
    scroll.scroll_vertical = 0
    await create_timer(0.3).timeout
    if not check(scroll.scroll_vertical == 0, "Manual scrolling did not pause auto-scroll"):
        return
    back.pressed.emit()
    await process_frame
    if not check(menu_button.is_visible_in_tree() and menu_button.has_focus(), "Back did not restore the main menu"):
        return
    menu_button.pressed.emit()
    await process_frame
    var escape := InputEventKey.new()
    escape.keycode = KEY_ESCAPE
    escape.pressed = true
    root.push_input(escape)
    await process_frame
    if not check(menu_button.is_visible_in_tree() and not menu.has_node("CreditsScreen"),
            "Escape did not close the credits"):
        return
    print("SHARED_CREDITS PASS")
    quit()
