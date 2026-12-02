extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func click(window: Window, control: Control, local_point := Vector2.INF) -> void:
    var center := control.get_global_rect().get_center() if local_point == Vector2.INF else control.get_global_transform() * local_point
    if window != root:
        center += Vector2(window.position)
    var motion := InputEventMouseMotion.new()
    motion.position = center
    motion.global_position = center
    root.push_input(motion, true)
    assert(window.gui_get_hovered_control() == control,
        "Expected %s under pointer at %s, got %s" % [control.name, center, window.gui_get_hovered_control()])
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = center
        event.global_position = center
        event.button_index = MOUSE_BUTTON_LEFT
        event.button_mask = MOUSE_BUTTON_MASK_LEFT if pressed else 0
        event.pressed = pressed
        root.push_input(event, true)

func press_key(key: Key) -> void:
    for pressed in [true, false]:
        var event := InputEventKey.new()
        event.keycode = key
        event.physical_keycode = key
        event.pressed = pressed
        root.push_input(event, true)

func matches_original_portrait(deals: Node, civilization: int, texture: Texture2D) -> bool:
    if texture == null:
        return false
    # Keep the temporary readback Image in Godot so it is freed after the comparison.
    var image := texture.get_image()
    var expected := Marshalls.base64_to_raw(deals.call("original_portrait_pixels", civilization))
    return image != null and image.get_size() == Vector2i(115, 115) and image.get_data() == expected

func check_domestic_columns(domestic: Control) -> void:
    await process_frame
    var background := domestic.get_node("Background")
    var scroll := background.get_node("ScrollContainer") as ScrollContainer
    var rows := scroll.get_node("VBoxContainer")
    var first := rows.get_child(0) as HBoxContainer
    var second := rows.get_child(1) as HBoxContainer
    var city := first.get_child(1) as Button
    var food := first.get_child(2) as Label
    var people := first.get_child(9) as Control
    var production := first.get_child(10) as Label
    var maintenance := background.get_node("MaintenanceIcon") as TextureRect
    assert(maintenance.texture != null)
    assert(absf(food.get_global_rect().get_center().x - background.get_node("FullFood").get_global_rect().get_center().x) < 8)
    assert(people.get_child_count() > 0)
    for portrait: TextureRect in people.get_children():
        assert(portrait.texture != null and Rect2(Vector2.ZERO, people.size).encloses(portrait.get_rect()))

    var original_city := city.text
    var original_production := production.text
    city.text = "A city name wide enough to shift every column in the old layout"
    production.text = "An unusually long production project\n5 turns"
    await process_frame
    assert(is_equal_approx(food.position.x, second.get_child(2).position.x))
    assert(first.size.x <= scroll.size.x and not scroll.get_h_scroll_bar().visible)
    city.text = original_city
    production.text = original_production

func run_test() -> void:
    assert(not ClassDB.class_exists("CSharpScript"))
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
    var deals := Node.new()
    deals.set_script(load("res://Tests/AdvisorDealSmoke.py"))
    root.add_child(deals)
    deals.call("prepare")
    change_scene_to_file("res://PythonGame.tscn")
    await process_frame
    await process_frame
    for frame in range(30):
        await process_frame
        if current_scene.call("awaiting_human"):
            break
    assert(current_scene.call("awaiting_human"))
    var advisors := current_scene.get_node("HUD/Bar/Advisors") as TextureButton
    assert(advisors.texture_normal != null and advisors.texture_hover != null)
    click(root, advisors)
    var menu := current_scene.get_node("AdvisorMenu") as PopupMenu
    assert(menu.visible and menu.item_count == 6)
    var names := ["Domestic", "Trade", "Military", "Foreign", "Cultural", "Science"]
    for index in names.size():
        assert(menu.get_item_text(index) == names[index] + " Advisor")
        assert(menu.get_item_accelerator(index) == KEY_F1 + index)
    menu.set_focused_item(0)
    press_key(KEY_ENTER)
    var domestic := current_scene.get_node("HUD/DomesticAdvisor") as Control
    assert(domestic.visible)
    await check_domestic_columns(domestic)
    var before_orders: int = current_scene.call("selected_unit")
    press_key(KEY_SPACE)
    press_key(KEY_ENTER)
    assert(current_scene.call("awaiting_human") and current_scene.call("selected_unit") == before_orders)
    assert(not current_scene.get_node("CityRiotWarning").visible)
    press_key(KEY_F4)
    var foreign := current_scene.get_node("HUD/ForeignAdvisor") as Control
    assert(foreign.visible and not domestic.visible)
    press_key(KEY_ESCAPE)
    assert(not foreign.visible and not current_scene.get_node("QuitGame").visible)
    await process_frame
    click(root, current_scene.get_node("HUD/Bar/Menu"))
    var game_menu := current_scene.get_node("GameMenu") as Window
    await process_frame
    click(game_menu, game_menu.get_node("Contents/Advisors"))
    assert(not game_menu.visible and menu.visible)
    menu.set_focused_item(3)
    press_key(KEY_ENTER)
    assert(foreign.visible and not domestic.visible)
    press_key(KEY_ESCAPE)
    await process_frame
    var pages := {"show_cultural_advisor": "CulturalAdvisor", "show_trade_advisor": "TradeAdvisor", "show_military_advisor": "MilitaryAdvisor", "show_foreign_advisor": "ForeignAdvisor"}
    for action in pages:
        var shortcut := InputEventAction.new()
        shortcut.action = action
        shortcut.pressed = true
        Input.parse_input_event(shortcut)
        await process_frame
        var page := current_scene.get_node("HUD/" + pages[action])
        assert(page.visible)
        var panel := page.get_node("%ReportPanel")
        var report := panel.get_node("Report") as ItemList
        assert(report.item_count > 0)
        assert(panel.get_node("Portrait").texture != null)
        if pages[action] == "CulturalAdvisor":
            assert("culture" in report.get_item_text(0))
        if pages[action] == "MilitaryAdvisor":
            assert(report.get_item_icon(0) != null)
            assert("Total Units" in panel.get_node("Support/Total").text)
        if pages[action] == "ForeignAdvisor":
            page.get_node("%Tabs/DetailsButton").emit_signal("pressed")
            assert(page.get_node("%Tabs/Details").visible)
            page.get_node("%Tabs/TradesButton").emit_signal("pressed")
            assert(report.item_count == 2)
            assert("Inbound" in report.get_item_text(0) and "7 gold per turn" in report.get_item_text(0))
            assert("Outbound" in report.get_item_text(1) and "Iron" in report.get_item_text(1))
            assert("Delivering" in report.get_item_text(1))
            deals.call("clear")
            page.call("ShowAdvisor")
            assert(report.item_count == 1 and report.get_item_text(0) == "No active trade agreements.")
            page.get_node("%Tabs/TreatiesButton").emit_signal("pressed")
            var has_treaties := false
            for index in range(report.item_count):
                var row := report.get_item_text(index)
                if "At peace" in row and "Right of passage" in row and "Mutual protection pact" in row:
                    has_treaties = true
                    break
            assert(has_treaties)
        await RenderingServer.frame_post_draw
        root.get_texture().get_image().save_png("res://../.tools/python-" + pages[action] + ".png")
        panel.get_node("Exit").emit_signal("pressed")
        assert(not page.visible)
        current_scene.call("open_static_report", action)
        assert(page.visible and report.item_count > 0)
    current_scene.get_node("HUD/ForeignAdvisor").get_node("%ReportPanel/Exit").emit_signal("pressed")
    var partner: int = deals.call("prepare_resource_offer")
    current_scene.call("show_diplomacy", partner)
    var diplomacy := current_scene.get_node("Diplomacy") as AcceptDialog
    var contacts := diplomacy.get_node("Contents/Contacts") as OptionButton
    var leader := diplomacy.get_node("LeaderFrame/Leader") as TextureRect
    var partner_index := contacts.selected
    assert(leader.visible and matches_original_portrait(deals, partner, leader.texture))
    assert(contacts.item_count > 1)
    var other_index := (partner_index + 1) % contacts.item_count
    var title := diplomacy.title
    contacts.select(other_index)
    contacts.emit_signal("item_selected", other_index)
    assert(diplomacy.title != title)
    assert(leader.visible and matches_original_portrait(deals, contacts.get_selected_id(), leader.texture))
    contacts.select(partner_index)
    contacts.emit_signal("item_selected", partner_index)
    current_scene.get_node("Diplomacy/Contents/Negotiate").emit_signal("pressed")
    var trade := current_scene.get_node("Trade") as ConfirmationDialog
    assert(trade.visible and not diplomacy.visible)
    var negotiation_leader := trade.get_node("LeaderFrame/Leader") as TextureRect
    assert(negotiation_leader.visible and matches_original_portrait(deals, partner, negotiation_leader.texture))
    var offers := trade.get_node("Contents/Terms/Give/Technologies") as ItemList
    var iron_row := -1
    for index in range(offers.item_count):
        if offers.get_item_text(index) == "Iron · 20 turns":
            iron_row = index
            break
    assert(iron_row >= 0)
    offers.select(iron_row, false)
    offers.emit_signal("multi_selected", iron_row, true)
    var selected_offers := trade.get_node("Contents/Terms/Give/SelectedTerms") as ItemList
    assert(selected_offers.item_count == 1 and selected_offers.get_item_text(0) == "Iron · 20 turns")
    await process_frame
    await RenderingServer.frame_post_draw
    click(trade, selected_offers, selected_offers.get_item_rect(0).get_center())
    assert(selected_offers.item_count == 0 and not offers.is_selected(iron_row))
    offers.select(iron_row, false)
    offers.emit_signal("multi_selected", iron_row, true)
    assert("You offer 20 gold" in trade.get_node("Contents/Value").text)
    await process_frame
    click(trade, trade.get_node("Contents/Submit"))
    assert(deals.call("check_resource_offer"))
    assert(not trade.visible and diplomacy.visible)

    var wartime_partner: int = deals.call("prepare_wartime_contact")
    current_scene.call("show_diplomacy", wartime_partner)
    var audience := diplomacy.get_node("Contents/Negotiate") as Button
    assert(audience.text == "Request an Audience")
    await process_frame
    click(diplomacy, audience)
    var refusal := current_scene.get_node("MilitaryNotice") as AcceptDialog
    assert(not diplomacy.visible and not trade.visible and refusal.visible)
    assert(refusal.title == "Foreign Advisor" and "refused to acknowledge our envoy" in refusal.get_node("Contents/Message").text)
    assert(refusal.get_node("Contents/Portrait").texture.get_size() == Vector2(149, 110))
    await process_frame
    click(refusal, refusal.get_node("Contents/Acknowledge"))
    deals.call("allow_peace_talks")
    current_scene.call("show_diplomacy", wartime_partner)
    assert(audience.text == "Negotiate Peace")
    await process_frame
    click(diplomacy, audience)
    var treaty := trade.get_node("Contents/PeaceTreaty") as CheckBox
    var terms := trade.get_node("Contents/Terms") as Control
    var submit_peace := trade.get_node("Contents/Submit") as Button
    assert(trade.visible and treaty.visible and not treaty.button_pressed)
    assert(not terms.visible and submit_peace.disabled)
    await process_frame
    click(trade, treaty)
    assert(treaty.button_pressed and terms.visible and not submit_peace.disabled)
    var reparation := terms.get_node("Give/Gold") as SpinBox
    reparation.value = 7
    click(trade, treaty)
    assert(not terms.visible and submit_peace.disabled and reparation.value == 0)
    click(trade, treaty)
    assert(terms.visible and reparation.value == 0)
    await process_frame
    click(trade, submit_peace)
    assert(diplomacy.visible and not trade.visible and deals.call("check_peace_treaty"))

    var declaration: String = deals.call("prepare_incoming_offer")
    change_scene_to_file("res://PythonGame.tscn")
    await process_frame
    await process_frame
    diplomacy = current_scene.get_node("Diplomacy") as AcceptDialog
    trade = current_scene.get_node("Trade") as ConfirmationDialog
    var military := current_scene.get_node("MilitaryNotice") as AcceptDialog
    for frame in range(30):
        if military.visible:
            break
        await process_frame
    assert(military.visible and not trade.visible and military.get_node("Contents/Message").text == declaration)
    await process_frame
    click(military, military.get_node("Contents/Acknowledge"))
    var submit := trade.get_node("Contents/Submit") as Button
    for frame in range(30):
        if trade.visible:
            break
        await process_frame
    assert(trade.visible and submit.text == "Accept Offer")
    assert(Rect2(Vector2.ZERO, Vector2(trade.size)).encloses(submit.get_global_rect()))
    negotiation_leader = trade.get_node("LeaderFrame/Leader") as TextureRect
    assert(negotiation_leader.visible and matches_original_portrait(deals, partner, negotiation_leader.texture))
    var payment := trade.get_node("Contents/Terms/Receive/Gold") as SpinBox
    offers = trade.get_node("Contents/Terms/Give/Technologies") as ItemList
    var selected := offers.get_selected_items()
    assert(payment.value == 20 and selected.size() == 1 and offers.get_item_text(selected[0]) == "Iron · 20 turns")
    var selected_requests := trade.get_node("Contents/Terms/Receive/SelectedTerms") as ItemList
    assert(selected_requests.item_count == 1 and selected_requests.get_item_text(0) == "20 gold")
    await RenderingServer.frame_post_draw
    click(trade, selected_requests, selected_requests.get_item_rect(0).get_center())
    assert(payment.value == 0 and selected_requests.item_count == 0 and submit.text == "Make Counteroffer")
    payment.value = 21
    assert(submit.text == "Make Counteroffer")
    await process_frame
    click(trade, submit)
    var status := trade.get_node("Contents/Status") as Label
    assert(trade.visible and "want 21 gold" in status.text, "Offer status: " + status.text)
    assert(deals.call("check_counteroffer", false, false))
    payment.value = 19
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-trade.png")
    click(trade, submit)
    assert(not trade.visible and diplomacy.visible and deals.call("check_counteroffer", true, false), "Offer status: " + status.text)
    click(diplomacy, diplomacy.get_ok_button())
    await process_frame
    await process_frame
    assert(not diplomacy.visible and not military.visible and deals.call("check_counteroffer", true, true))

    print("ADVISOR_REPORTS_SMOKE: PASS — original portraits, refused audience, explicit peace treaty, Iron agreement and AI counteroffers")
    current_scene.queue_free()
    deals.queue_free()
    fixture.queue_free()
    await process_frame
    quit(0)
