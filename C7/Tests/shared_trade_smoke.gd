extends SceneTree

# From C7: PYTHONPATH=. python Tests/make_trade_fixture.py /tmp/trade.c7py
# Set OPENCIV3_TEST_TRADE_SAVE to that file for either runner.


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func click_caption(panel: Node, caption: String) -> bool:
    for button in panel.find_children("*", "Button", true, false):
        if button.text == caption and not button.disabled:
            button.pressed.emit()
            return true
    return false


func run() -> void:
    root.size = Vector2i(850, 580)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    var fixture := OS.get_environment("OPENCIV3_TEST_TRADE_SAVE")
    if not check(FileAccess.file_exists(fixture), "Set OPENCIV3_TEST_TRADE_SAVE to the Rome trade fixture"):
        return
    var opened: String = shell.open_campaign(fixture)
    if not check(opened.is_empty(), opened):
        return
    var game: Node = shell.game
    var panel: Control = shell.native_interface
    shell.show_diplomacy("China")
    if not check(click_caption(panel, "Negotiate Trade"), "Diplomacy did not offer negotiations"):
        return
    var before: Dictionary = JSON.parse_string(game.trade_options("China"))
    var treasury := int(before.give.gold)
    var receive := panel.find_child("ReceiveGold", true, false) as SpinBox
    var goods := panel.find_child("GiveTradeGoods", true, false) as ItemList
    var submit := panel.find_child("TradeSubmit", true, false) as Button
    var feedback := panel.find_child("TradeFeedback", true, false) as Label
    var frame := panel.find_child("Frame", true, false) as Control
    var portrait := panel.find_child("DiplomacyPortrait", true, false) as TextureRect
    await process_frame
    await process_frame
    if not check(submit != null and receive != null and goods != null and portrait != null
            and frame.get_global_rect().encloses(submit.get_global_rect())
            and root.get_visible_rect().encloses(frame.get_global_rect()),
            "The trade panel lacked the leader art, terms, or usable frame"):
        return
    var screenshot := OS.get_environment("OPENCIV3_TEST_TRADE_SCREENSHOT")
    if not screenshot.is_empty() and DisplayServer.get_name() != "headless":
        RenderingServer.force_draw()
        root.get_texture().get_image().save_png(screenshot)

    root.size = Vector2i(400, 420)
    for _frame in range(5):
        await process_frame
    var body := panel.find_child("BodyScroll", true, false) as ScrollContainer
    var give := panel.find_child("GiveGold", true, false) as SpinBox
    if not check(body.get_global_rect().encloses(give.get_global_rect())
            and body.get_global_rect().encloses(receive.get_global_rect())
            and give.editable and receive.editable and portrait.get_parent().name == "Header",
            "The compact trade screen hid the offer amounts behind the portrait"):
        return
    receive.get_line_edit().text = "7"
    submit.pressed.emit()
    var unchanged: Dictionary = JSON.parse_string(game.trade_options("China"))
    if not check("value your offer" in feedback.text and not feedback.text.begins_with("Native command error")
            and int(unchanged.give.gold) == treasury
            and int(unchanged.receive.gold) == int(before.receive.gold), feedback.text):
        return
    for _frame in range(5):
        await process_frame
    var footer := panel.find_child("Footer", true, false) as Control
    if not check(footer.get_global_rect().encloses(feedback.get_global_rect())
            and frame.get_global_rect().encloses(footer.get_global_rect()) and body.scroll_vertical == 0,
            "The rejected offer's reason fell outside the compact trade footer"):
        return
    if not screenshot.is_empty() and DisplayServer.get_name() != "headless":
        await RenderingServer.frame_post_draw
        if not check(root.get_texture().get_image().save_png(screenshot.get_basename() + "-compact.png") == OK,
                "Could not capture the compact trade rejection"):
            return
    root.size = Vector2i(850, 580)
    for _frame in range(5):
        await process_frame
    if not check(portrait.get_parent().name == "Body" and int(receive.value) == 7,
            "Widening the trade screen lost the desktop portrait layout or the draft"):
        return
    give.get_line_edit().text = str(treasury)
    submit.pressed.emit()
    unchanged = JSON.parse_string(game.trade_options("China"))
    if not check("too one-sided" in feedback.text and int(unchanged.give.gold) == treasury, feedback.text):
        return
    for payment_field in [give, receive]:
        payment_field.get_line_edit().text = "0"
        payment_field.apply()
    await process_frame
    var bronze := -1
    var alphabet := -1
    for row in goods.item_count:
        if goods.get_item_text(row) == "Bronze Working":
            bronze = row
        elif goods.get_item_text(row) == "Alphabet":
            alphabet = row
    if not check(bronze >= 0 and alphabet >= 0, "The fixture lacked two technologies to offer"):
        return
    goods.select(alphabet, false)
    goods.multi_selected.emit(alphabet, true)
    goods.select(bronze, false)
    goods.multi_selected.emit(bronze, true)
    if not check(goods.get_selected_items() == PackedInt32Array([bronze]),
            "Selecting another technology did not replace the first"):
        return
    # Bronze Working is worth 20 here. With 20 gold sent and 30 returned,
    # the price paid for the technology is only 10 gold.
    give.get_line_edit().text = "20"
    receive.get_line_edit().text = "30"
    submit.pressed.emit()
    unchanged = JSON.parse_string(game.trade_options("China"))
    if not check("too one-sided" in feedback.text and int(unchanged.give.gold) == treasury
            and unchanged.give.technologies == before.give.technologies,
            "Gold paid in both directions hid a half-price technology: " + feedback.text):
        return
    for payment_field in [give, receive]:
        payment_field.get_line_edit().text = "0"
        payment_field.apply()
    await process_frame
    if not check(click_caption(panel, "Suggest Terms") and receive.value > 0
            and "would accept" in feedback.text, feedback.text):
        return
    var payment := int(receive.value)
    submit.pressed.emit()
    if not check(click_caption(panel, "Close"),
            "Submitting the suggested terms did not confirm the agreement: " + feedback.text):
        return
    var after: Dictionary = JSON.parse_string(game.trade_options("China"))
    if not check(int(after.give.gold) == treasury + payment
            and int(after.receive.gold) + payment == int(before.receive.gold)
            and after.give.technologies.size() == before.give.technologies.size() - 1,
            "An accepted offer did not transfer gold and Bronze Working"):
        return

    if not check_save(shell, after):
        return
    for response in ["reject", "accept", "counteroffer"]:
        if not await check_incoming(shell, fixture, response):
            return
    if not await check_refused_audience(shell, fixture):
        return
    print("SHARED_TRADE PASS")
    quit()


func check_refused_audience(shell: Node, fixture: String) -> bool:
    var opened: String = shell.open_campaign(fixture)
    if not check(opened.is_empty(), opened):
        return false
    root.size = Vector2i(640, 420)
    shell.show_diplomacy("China")
    var panel: Control = shell.native_interface
    if not check(click_caption(panel, "Declare War"), "Diplomacy did not offer to declare war"):
        return false
    await process_frame
    await process_frame
    var warning := panel.find_child("DiplomaticWarWarning", true, false) as Label
    var advisor := panel.find_child("PopupAdvisorPortrait", true, false) as TextureRect
    var frame := panel.find_child("Frame", true, false) as Control
    var footer := panel.find_child("Footer", true, false) as Control
    var terms: Dictionary = JSON.parse_string(shell.game.trade_options("China"))
    if not check(warning != null and warning.text == "Declare war on China?"
            and advisor != null and advisor.texture != null and not bool(terms.get("at_war", true))
            and root.get_visible_rect().encloses(frame.get_global_rect())
            and frame.get_global_rect().encloses(footer.get_global_rect()),
            "The war warning did not preserve peace, show the Military Advisor, or fit the window"):
        return false
    if DisplayServer.get_name() != "headless":
        var screenshot := OS.get_environment("OPENCIV3_TEST_WAR_SCREENSHOT")
        if not screenshot.is_empty():
            await RenderingServer.frame_post_draw
            root.get_texture().get_image().save_png(screenshot)
    var escape := InputEventKey.new()
    escape.keycode = KEY_ESCAPE
    escape.pressed = true
    root.push_input(escape)
    var contacts := panel.find_child("DiplomacyContact", true, false) as OptionButton
    if not check(contacts != null and contacts.get_item_text(contacts.selected) == "China · Peace"
            and click_caption(panel, "Declare War") and click_caption(panel, "Confirm Declaration"),
            "Escape did not return to China at peace, or the declaration could not be confirmed"):
        return false
    var status := panel.find_child("DiplomacyStatus", true, false) as Label
    if not check(status != null and status.text == "Their leader refuses to negotiate.",
            "The diplomacy screen did not show the refusal after declaring war"):
        return false
    if not check(click_caption(panel, "Request an Audience"), "The refused leader did not offer an audience request"):
        return false
    for label in panel.find_children("*", "Label", true, false):
        if "refuses to negotiate" in label.text:
            return true
    return check(false, "The audience request did not report the refusal")


func check_save(shell: Node, expected: Dictionary) -> bool:
    var game: Node = shell.game
    var extension := ".c7py" if OS.has_environment("OPENCIV3_REFERENCE_ROOT") else ".c7native"
    var save_path := "user://trade-check-%d%s" % [OS.get_process_id(), extension]
    var saved: String = game.save_game(save_path)
    if not check(saved.begins_with("Saved "), saved):
        return false
    var loaded: String = shell.open_campaign(save_path)
    DirAccess.remove_absolute(ProjectSettings.globalize_path(save_path))
    if not check(loaded.is_empty(), loaded):
        return false
    var restored: Dictionary = JSON.parse_string(game.trade_options("China"))
    return check(restored == expected, "Reloading the campaign lost an accepted agreement")


func check_incoming(shell: Node, fixture: String, response: String) -> bool:
    var opened: String = shell.open_campaign(fixture)
    if not check(opened.is_empty(), opened):
        return false
    var game: Node = shell.game
    var report: String = game.command("end interactive")
    if not check("China proposed a trade" in report, report):
        return false
    shell.status.text = report
    shell.show_trade_offer()
    var panel: Control = shell.native_interface
    var before: Dictionary = JSON.parse_string(game.trade_options(""))
    var submit := panel.find_child("TradeSubmit", true, false) as Button
    if not check(submit != null and submit.text == "Accept Offer", "The incoming terms did not populate"):
        return false
    if response == "reject":
        if not check(click_caption(panel, "Reject Offer"), "The offer could not be rejected"):
            return false
        var rejected: Dictionary = JSON.parse_string(game.trade_options("China"))
        return check(not rejected.has("error") and int(rejected.turn) == 1
                and rejected.receive.technologies == before.receive.technologies,
                "Rejecting did not resume the turn or changed the offered technology")
    var paid := int(before.draft.give.gold)
    var received := int(before.draft.receive.gold)
    if response == "counteroffer":
        var give := panel.find_child("GiveGold", true, false) as SpinBox
        paid += 1
        give.get_line_edit().text = str(paid)
        give.apply()
        await process_frame
        if not check(submit.text == "Make Counteroffer", "Editing an offer did not enable a counteroffer"):
            return false
    submit.pressed.emit()
    var feedback := panel.find_child("TradeFeedback", true, false) as Label
    if not check(feedback == null, feedback.text if feedback != null else ""):
        return false
    var held: Dictionary = JSON.parse_string(game.trade_options(""))
    if not check(not held.has("error") and int(held.turn) == 0
            and held.receive.technologies.is_empty()
            and int(held.give.gold) == int(before.give.gold) + received - paid,
            "The agreement did not transfer the negotiated terms while paused: " + str(held)):
        return false
    if not check(click_caption(panel, "Continue"), "The accepted offer could not resume the AI turn"):
        return false
    var resumed: Dictionary = JSON.parse_string(game.trade_options("China"))
    if not check(not resumed.has("error") and int(resumed.turn) == 1
            and resumed.receive.technologies.is_empty(), "Continuing did not finish the AI turn"):
        return false
    return check_save(shell, resumed)
