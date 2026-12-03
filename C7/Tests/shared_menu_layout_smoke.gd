extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func fits(interface: Control, short := false, city := false) -> bool:
    var menu := interface.get_node("MenuFrame") as Control
    var bounds := (menu.get_node("Frame") as Control).get_global_rect()
    if not check(root.get_visible_rect().encloses(bounds), "Menu frame left the viewport: %s" % str(bounds)):
        return false
    var regions := ["Header", "BodyScroll"] if city else ["Header", "BodyScroll", "Footer"]
    for name in regions:
        var region := menu.find_child(name, true, false) as Control
        if not check(bounds.encloses(region.get_global_rect()), "%s left the frame" % name):
            return false
    var scroll := menu.find_child("BodyScroll", true, false) as ScrollContainer
    var footer := menu.find_child("Footer", true, false) as HBoxContainer
    if not check(not scroll.get_h_scroll_bar().visible and (city or footer.get_child_count() > 0),
            "The menu lost its footer or requires horizontal scrolling"):
        return false
    if short and not check(scroll.get_v_scroll_bar().visible,
            "The long menu body should scroll while its actions stay inside the frame"):
        return false
    for button in menu.find_children("*", "BaseButton", true, false):
        var rect: Rect2 = button.get_global_rect()
        if not check(rect.position.x >= bounds.position.x and rect.end.x <= bounds.end.x,
                "Button '%s' extends beyond the frame" % button.name):
            return false
    return true


func settle() -> void:
    for frame in range(5):
        await process_frame


func capture(name: String) -> void:
    var output := OS.get_environment("OPENCIV3_MENU_LAYOUT_CHECK")
    if output.is_empty() or DisplayServer.get_name() == "headless":
        return
    RenderingServer.force_draw()
    root.get_texture().get_image().save_png(output.path_join(name + ".png"))


func run() -> void:
    root.size = Vector2i(1152, 768)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    shell.start_new_campaign("Rome", "Chieftain")
    var interface: Control = shell.native_interface
    interface.show_game_menu()
    await settle()
    if not fits(interface):
        return
    await capture("game-menu")

    interface.hide()
    root.size = Vector2i(400, 420)
    await settle()
    var toolbar: Container = shell.hud_status.get_parent()
    var toolbar_bounds := (toolbar.get_parent() as Control).get_global_rect()
    for control: Control in toolbar.get_children():
        if not check(root.get_visible_rect().encloses(control.get_global_rect()),
                "The campaign HUD control '%s' left the compact viewport" % control.get("text")):
            return
        if not check(toolbar_bounds.encloses(control.get_global_rect()),
                "The campaign HUD control '%s' left its panel" % control.get("text")):
            return
    if not check(root.get_visible_rect().encloses(shell.next_turn_button.get_global_rect()),
            "The Next Turn button left the compact viewport"):
        return
    var order_panel := shell.next_turn_button.get_parent().get_parent() as Control
    var order_bounds := order_panel.get_global_rect()
    if not check(root.get_visible_rect().encloses(order_bounds), "The compact command bar left the viewport"):
        return
    for action: Button in shell.unit_buttons.values():
        if action.visible and not check(order_bounds.encloses(action.get_global_rect()),
                "The unit action '%s' left the compact command bar" % action.text):
            return
    var minimap := shell.game.find_children("*", "PythonMiniMap", false, false).front() as Control
    var minimap_frame := minimap.get_global_transform() * Rect2(-25.0, -12.0, 280.0, 130.0)
    var unit_panel := shell.unit_panel as Control
    if not check(minimap_frame.end.x < unit_panel.get_global_rect().position.x
            and minimap_frame.end.y < order_bounds.position.y, "The compact minimap overlaps the unit HUD"):
        return
    var compact_height := toolbar.size.y
    var compact_order_height := order_panel.size.y
    await capture("compact-campaign-toolbar")
    root.size = Vector2i(1152, 768)
    await settle()
    if not check(order_panel.size.y < compact_order_height, "The command bar did not return to one row"):
        return
    if not check(minimap.scale.is_equal_approx(Vector2.ONE), "The minimap did not return to full size"):
        return
    await capture("wide-unit-orders")
    root.size = Vector2i(640, 420)
    await settle()
    if not check(toolbar.size.y < compact_height, "The toolbar did not return to one row"):
        return
    interface.show_game_menu()
    await settle()
    var shortcuts: Button
    for button in interface.find_children("*", "Button", true, false):
        if button.text == "Keyboard Shortcuts":
            shortcuts = button
            break
    if not check(shortcuts != null, "Game Menu lost the Keyboard Shortcuts button"):
        return
    shortcuts.pressed.emit()
    await settle()
    var title := interface.find_child("MenuTitle", true, false) as Label
    if not fits(interface) or not check(title != null and title.text == "Keyboard Shortcuts",
            "The Game Menu did not open the keyboard controls"):
        return
    await capture("compact-keyboard-shortcuts")

    root.size = Vector2i(1152, 768)
    shell.show_research()
    await settle()
    if not fits(interface) or not check(interface.find_child("ResearchChoices", true, false).item_count > 0,
            "Science Advisor lost the list of available technologies"):
        return
    await capture("science-advisor")
    var research := interface.find_child("ResearchChoices", true, false) as OptionButton
    for index in research.item_count:
        if research.get_item_text(index) == "Masonry":
            research.select(index)
            research.item_selected.emit(index)
            break
    if not check(research.text == "Masonry", "Masonry was absent from the research menu"):
        return
    interface.find_child("ApplyResearchChoice", true, false).pressed.emit()
    if not check(interface.find_child("CurrentResearch", true, false).text == "Masonry",
            "The research button did not update the current technology"):
        return


    root.size = Vector2i(640, 420)
    shell.advisor_report.text = "Trade terms include gold, resources, and technology.\n".repeat(40)
    interface.show_trade_offer()
    await settle()
    if not fits(interface, true):
        return
    await capture("compact-trade-menu")

    root.size = Vector2i(800, 540)
    shell.show_diplomacy()
    await settle()
    if not fits(interface):
        return
    var contacts := interface.find_child("DiplomacyContact", true, false) as OptionButton
    if not check(contacts != null and contacts.visible, "Diplomacy contacts are missing from the frame"):
        return
    shell.show_economy()
    await settle()
    if not fits(interface):
        return
    var rate := interface.find_child("ScienceRate", true, false) as HSlider
    var source := shell.get_node("CanvasLayer/AdvisorPanel/ScienceRate") as Range
    rate.value = 2 if source.value != 2 else 3
    if not check(source.value == rate.value, "The economy slider did not set the science rate"):
        return
    await settle()
    await capture("domestic-advisor")

    root.size = Vector2i(1152, 768)
    shell.show_production()
    await settle()
    var cards := interface.find_child("CityCards", true, false) as GridContainer
    if not fits(interface, false, true) or not check(cards.columns == 4, "Desktop city cards should share one row"):
        return
    var desktop_scroll: ScrollContainer = interface.get_node("MenuFrame").scroll_body()
    if not check(not desktop_scroll.get_v_scroll_bar().visible, "Starting city actions should fit at desktop size"):
        return
    await capture("city-desktop")

    root.size = Vector2i(640, 420)
    await settle()
    if not fits(interface, true, true) or not check(cards.columns == 2, "Compact city cards should wrap"):
        return
    var menu: Control = interface.get_node("MenuFrame")
    var scroll: ScrollContainer = menu.scroll_body()
    var header := menu.find_child("Header", true, false) as Control
    var header_position := header.global_position
    await capture("city-compact")
    scroll.scroll_vertical = 160
    await settle()
    if not check(scroll.scroll_vertical == 160 and header.global_position == header_position,
            "Scrolling moved the city navigation with the cards"):
        return
    shell.show_production()
    await settle()
    scroll = interface.get_node("MenuFrame").scroll_body()
    if not check(scroll.scroll_vertical == 160, "Refreshing the city reset the scroll position"):
        return
    await capture("city-compact-scrolled")
    interface.close_city()
    root.size = Vector2i(400, 420)
    await settle()
    var click := InputEventMouseButton.new()
    click.button_index = MOUSE_BUTTON_LEFT
    click.position = shell.next_turn_button.get_global_rect().get_center()
    click.global_position = click.position
    click.pressed = true
    root.push_input(click, true)
    var release := click.duplicate() as InputEventMouseButton
    release.pressed = false
    root.push_input(release, true)
    await settle()
    if not check("Turn 1" in shell.game.campaign_status(), "Clicking Next Turn did not advance the compact campaign"):
        return
    print("SHARED_MENU_LAYOUT PASS")
    quit()
