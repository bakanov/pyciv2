extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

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
            assert("Route interrupted" in report.get_item_text(1))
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
    current_scene.call("show_diplomacy", deals.call("prepare_resource_offer"))
    current_scene.get_node("Diplomacy/Contents/Negotiate").emit_signal("pressed")
    var offers := current_scene.get_node("Diplomacy/Negotiation/Contents/Terms/Give/Technologies") as ItemList
    var iron_row := -1
    for index in range(offers.item_count):
        if offers.get_item_text(index) == "Iron · 20 turns":
            iron_row = index
            break
    assert(iron_row >= 0)
    offers.select(iron_row, false)
    current_scene.get_node("Diplomacy/Negotiation").emit_signal("confirmed")
    assert(deals.call("check_resource_offer"))
    print("ADVISOR_REPORTS_SMOKE: PASS — advisor tabs, trade status, and accepted 20-turn Iron agreement")
    current_scene.queue_free()
    deals.queue_free()
    fixture.queue_free()
    await process_frame
    quit(0)
