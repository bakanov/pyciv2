extends SceneTree

# From C7: PYTHONPATH=. python Tests/make_advisor_fixture.py /tmp/advisors.c7py
# Set OPENCIV3_TEST_ADVISOR_SAVE to that file.


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func press_key(key: Key) -> void:
    var event := InputEventKey.new()
    event.keycode = key
    event.pressed = true
    root.push_input(event)


func visible_text(panel: Control) -> String:
    var lines := PackedStringArray()
    for label in panel.find_children("*", "Label", true, false):
        if label.is_visible_in_tree():
            lines.append(label.text)
    return "\n".join(lines)


func click_caption(panel: Control, caption: String) -> bool:
    for button in panel.find_children("*", "Button", true, false):
        if button.is_visible_in_tree() and not button.disabled and button.text == caption:
            button.pressed.emit()
            return true
    return false


func run() -> void:
    root.size = Vector2i(700, 500)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    await create_timer(0.10).timeout
    var fixture := OS.get_environment("OPENCIV3_TEST_ADVISOR_SAVE")
    if not check(FileAccess.file_exists(fixture), "Set OPENCIV3_TEST_ADVISOR_SAVE"):
        return
    var error: String = shell.open_campaign(fixture)
    if not check(error.is_empty(), error):
        return
    var panel: Control = shell.native_interface
    await process_frame
    press_key(KEY_F7)
    await process_frame
    await process_frame
    var text := visible_text(panel)
    var frame := panel.find_child("Frame", true, false) as PanelContainer
    if not check("Wonders of the World" in text and "The Pyramids · Rome" in text
            and "The Hanging Gardens · Location undisclosed" in text and "Beijing" not in text
            and frame != null and frame.get_theme_stylebox("panel") is StyleBoxTexture
            and root.get_visible_rect().encloses(frame.get_global_rect()),
            "The Wonders report lost known information, leaked a location, or lacked its frame. " + text):
        return
    press_key(KEY_ESCAPE)
    await process_frame
    if not check(not panel.visible, "Escape did not close the Wonders report"):
        return

    press_key(KEY_F11)
    await process_frame
    await process_frame
    text = visible_text(panel)
    var cities := panel.find_child("LargestCities", true, false) as PanelContainer
    var totals := panel.find_child("CivilizationTotals", true, false) as PanelContainer
    if not check("Demographics" in text and "Rome" in text and "Visible City" in text
            and "Treasury · 37 gold" in text and "Beijing" not in text
            and cities != null and totals != null and cities.get_theme_stylebox("panel") is StyleBoxTexture
            and totals.get_theme_stylebox("panel") is StyleBoxTexture
            and not cities.get_global_rect().intersects(totals.get_global_rect()),
            "Demographics lost visibility, totals, or the original two-column artwork. " + text):
        return
    if not check(click_caption(panel, "Close"), "Could not close Demographics"):
        return

    for report in [[KEY_F2, "Trade Advisor", "at capital"],
                   [KEY_F3, "Military Advisor", "Unit Support"],
                   [KEY_F5, "Cultural Advisor", "per turn"]]:
        press_key(report[0])
        await process_frame
        text = visible_text(panel)
        if report[0] in [KEY_F2, KEY_F3]:
            var icon := panel.find_child("ReportIcon", true, false) as TextureRect
            if not check(icon != null and icon.texture != null, "The advisor lacked its original report icons"):
                return
        if not check(report[1] in text and report[2] in text and click_caption(panel, "Close"),
                "The advisor shortcut or its data was unavailable. " + text):
            return

    press_key(KEY_F4)
    await process_frame
    text = visible_text(panel)
    var portrait := panel.find_child("ReportAdvisorPortrait", true, false) as TextureRect
    if not check("Foreign Advisor" in text and "China" in text and "Right of passage" in text
            and portrait != null and portrait.texture != null
            and click_caption(panel, "Trades"), "Foreign treaties were unavailable. " + text):
        return
    text = visible_text(panel)
    if not check("Inbound · 7 gold per turn" in text and "Outbound · Silks · Route interrupted" in text
            and click_caption(panel, "Details"), "Trade directions or resource delivery status were lost. " + text):
        return
    text = visible_text(panel)
    if not check("Mao" in text and click_caption(panel, "Close"),
            "Foreign leader details were unavailable. " + text):
        return
    press_key(KEY_F4)
    await process_frame
    if not check("Mao" in visible_text(panel) and click_caption(panel, "Diplomacy"),
            "The Foreign Advisor lost its selected tab or access to negotiations"):
        return
    if not check("Diplomacy" in visible_text(panel) and click_caption(panel, "Close"),
            "The Foreign Advisor could not return to negotiations"):
        return
    panel.show_game_menu()
    if not check(click_caption(panel, "Advisors") and click_caption(panel, "Demographics"),
            "Reports were inaccessible from the Game Menu"):
        return
    if not check(click_caption(panel, "Close"), "Could not close the report"):
        return
    var connected := fixture.get_basename() + "-connected.c7py"
    error = shell.open_campaign(connected)
    if not check(error.is_empty(), error):
        return
    press_key(KEY_F4)
    await process_frame
    if not check(click_caption(panel, "Trades") and "Outbound · Silks · Delivering" in visible_text(panel),
            "The connected deal did not deliver the one agreed copy. " + visible_text(panel)):
        return
    if not check(click_caption(panel, "Close"), "Could not close Foreign Trades"):
        return
    press_key(KEY_F2)
    await process_frame
    text = visible_text(panel)
    if not check("Silks\nLuxury · 1 in borders · 0 at capital" in text,
            "The delivered copy remained in the exporting capital. " + text):
        return
    print("SHARED_ADVISORS PASS")
    quit()
