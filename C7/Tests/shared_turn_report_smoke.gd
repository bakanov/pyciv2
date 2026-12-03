extends SceneTree

# From C7: PYTHONPATH=. python Tests/make_turn_report_fixture.py /tmp/turn-report.c7py
# Set OPENCIV3_TEST_TURN_REPORT_SAVE to that file.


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


func check_ai_declaration(shell: Node, fixture: String) -> bool:
    var opened: String = shell.open_campaign(fixture)
    if not check(opened.is_empty(), opened):
        return false
    shell.set_preference("game", "prompt_for_research", false)
    shell.set_unit_animations(false)
    var game: Node = shell.game
    if not check("China (peace)" in game.command("contacts"), "China should start at peace"):
        return false
    shell.next_turn_button.pressed.emit()
    await process_frame
    var panel: Control = shell.native_interface
    var portrait := panel.find_child("PopupAdvisorPortrait", true, false) as TextureRect
    if not check(shell.presenting_turn and portrait != null and portrait.texture != null
            and "China declared war on you." in shell.turn_report,
            "China's declaration did not reach the shared Military Advisor: " + shell.turn_report):
        return false
    if not check("China (war)" in game.command("contacts"),
            "The Military Advisor announced a war that the game did not apply"):
        return false
    if not check("Treasury change +1 gold" in shell.turn_report,
            "The turn report lost the sign of a treasury gain: " + shell.turn_report):
        return false
    var screenshot := OS.get_environment("OPENCIV3_TEST_STRATEGY_SCREENSHOT")
    if not screenshot.is_empty() and DisplayServer.get_name() != "headless":
        await RenderingServer.frame_post_draw
        if not check(root.get_texture().get_image().save_png(screenshot) == OK,
                "Could not capture China's declaration"):
            return false
    if not check(click_caption(panel, "Continue"), "Could not dismiss China's declaration"):
        return false
    if not screenshot.is_empty() and DisplayServer.get_name() != "headless":
        panel.show_game_menu()
        if not check(click_caption(panel, "Turn Report (New)"), "Could not open the report after China's declaration"):
            return false
        await process_frame
        await RenderingServer.frame_post_draw
        if not check(root.get_texture().get_image().save_png(screenshot.get_basename() + "-report.png") == OK,
                "Could not capture the report after China's declaration"):
            return false
    shell.show_diplomacy("China")
    var status := panel.find_child("DiplomacyStatus", true, false) as Label
    if not check(status != null and status.text == "Their leader refuses to negotiate.",
            "Diplomacy did not show the refusal after China's declaration"):
        return false
    print("SHARED_AI_DECLARATION PASS")
    return true


func run() -> void:
    root.size = Vector2i(850, 580)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    # Allow startup audio to reach the mixer before the campaign closes the title screen.
    await create_timer(0.10).timeout
    var strategy := OS.get_environment("OPENCIV3_TEST_STRATEGY_SAVE")
    if not strategy.is_empty() and not await check_ai_declaration(shell, strategy):
        return
    var fixture := OS.get_environment("OPENCIV3_TEST_TURN_REPORT_SAVE")
    if not check(FileAccess.file_exists(fixture), "Set OPENCIV3_TEST_TURN_REPORT_SAVE"):
        return
    var opened: String = shell.open_campaign(fixture)
    if not check(opened.is_empty(), opened):
        return
    shell.set_preference("game", "prompt_for_research", false)
    shell.set_unit_animations(false)
    var game: Node = shell.game
    var panel: Control = shell.native_interface
    await process_frame
    shell.next_turn_button.pressed.emit()
    await process_frame
    if not check(shell.turn_report.is_empty() and click_caption(panel, "Reject Offer"),
            "The trade should pause turn processing before the report is available. " + game.native_status()):
        return

    await process_frame
    var title := panel.find_child("MenuTitle", true, false) as Label
    var portrait := panel.find_child("PopupAdvisorPortrait", true, false) as TextureRect
    if not check(shell.presenting_turn and title != null and title.text == "Military Advisor"
            and portrait != null and portrait.texture != null,
            "The barbarian raid did not open the shared Military Advisor. " + str(shell.turn_report)):
        return
    var turn: Dictionary = JSON.parse_string(game.unit_interface())
    if not check(int(turn.turn) == 2 and "Barbarians raided Rome" in shell.turn_report
            and "Treasury change" in shell.turn_report and "Discovered Pottery." in shell.turn_report
            and "Rome completed Barracks." in shell.turn_report,
            "The report lost a committed turn event: " + shell.turn_report):
        return
    var raid_tile := JSON.parse_string(game.map_context_data(54, 52)) as Dictionary
    if not check(raid_tile.get("foreign_units", [null]).is_empty(),
            "The barbarian still occupies Rome after the raid: " + str(raid_tile)):
        return
    if not check(click_caption(panel, "Continue") and not shell.presenting_turn,
            "Acknowledging the military notice did not return control"):
        return
    await create_timer(0.10).timeout
    if not check(shell.hud_status.text == "New Turn Report", "The HUD did not indicate an unread turn report"):
        return
    panel.show_game_menu()
    if not check(click_caption(panel, "Turn Report (New)") and not shell.turn_report_unread,
            "The new turn report was missing from the Game Menu or stayed unread"):
        return
    if not check(click_caption(panel, "Close"), "The turn report could not be closed"):
        return
    panel.show_game_menu()
    if not check(click_caption(panel, "Turn Report"), "The report could not be reopened"):
        return
    print("SHARED_TURN_REPORT PASS")
    shell.audio_cache.stop_stream(shell.preview_player)
    await create_timer(0.1).timeout
    quit()
