extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func run() -> void:
    root.size = Vector2i(1152, 768)
    OS.unset_environment("OPENCIV3_EXPERIMENTAL_AI")
    OS.unset_environment("OPENCIV3_REFERENCE_ROOT")
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    if not shell.has_node("ExperimentalAIPrompt"):
        shell.show_ai_mode_picker()
    var chooser := shell.get_node("ExperimentalAIPrompt") as ConfirmationDialog
    if not check(chooser.get_ok_button().text == "Yes" and chooser.get_cancel_button().text == "No", "AI mode choice is missing"):
        return
    chooser.get_cancel_button().pressed.emit()
    await process_frame
    if not check(not shell.experimental_ai and shell.save_mode() == "native" and not OS.has_environment("OPENCIV3_REFERENCE_ROOT"),
            "No did not retain the standard launch mode"):
        return
    shell.start_new_campaign("Rome", "Chieftain")
    await process_frame
    var city: Variant = JSON.parse_string(shell.game.city_interface(0))
    if not check(city is Dictionary and city.get("name") == "Rome", "The standard campaign failed to start"):
        return
    shell.show_preferences(shell.native_interface)
    if not check(shell.native_interface.find_child("AIAggressiveness", true, false) == null,
            "The experimental aggression setting appeared in standard mode"):
        return
    shell.native_interface.get_node("PreferencesPanel").close()
    var standard_save := OS.get_environment("OPENCIV3_STANDARD_TEST_SAVE")
    if not standard_save.is_empty():
        var standard_result: String = shell.game.load_game(standard_save)
        if not check(standard_result.begins_with("Loaded Python"), "The standard mode could not load its existing save: " + standard_result):
            return

    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    shell = current_scene
    shell.show_ai_mode_picker()
    chooser = shell.get_node("ExperimentalAIPrompt") as ConfirmationDialog
    chooser.get_ok_button().pressed.emit()
    await process_frame
    if not check(shell.experimental_ai and shell.save_mode() == "experimental" and OS.has_environment("OPENCIV3_REFERENCE_ROOT"),
            "Yes did not select Experimental AI mode"):
        return
    var previous_default: String = shell.default_ai_aggressiveness()
    shell.show_preferences(shell.native_menu)
    var menu_prefs: Node = shell.native_menu.get_node("PreferencesPanel")
    var menu_aggression := menu_prefs.find_child("AIAggressiveness", true, false) as OptionButton
    if not check(menu_aggression != null and menu_aggression.item_count == 3
            and menu_aggression.get_item_text(1) == "Balanced", "The three aggression presets are missing"):
        return
    menu_aggression.select(2)
    menu_aggression.item_selected.emit(2)
    menu_prefs.close()
    await process_frame
    var started: String = shell.start_new_campaign("Rome", "Chieftain")
    var new_level: String = shell.ai_aggressiveness(true).get("level", "")
    shell.ai_aggressiveness(false, previous_default)
    if not check(started.is_empty() and new_level == "more", "The selected default did not apply to a new campaign"):
        return
    var path := OS.get_environment("OPENCIV3_EXPERIMENTAL_TEST_SAVE")
    var partner := OS.get_environment("OPENCIV3_EXPERIMENTAL_TEST_PARTNER")
    if not check(not path.is_empty() and not partner.is_empty(), "Set the experimental smoke save and partner"):
        return
    var loaded: String = shell.game.load_game(path)
    if not check(loaded.begins_with("Loaded Python save"), "Experimental save did not load: " + loaded):
        return
    shell.enter_campaign(loaded)
    shell.show_preferences(shell.native_interface)
    var campaign_prefs: Node = shell.native_interface.get_node("PreferencesPanel")
    var campaign_aggression := campaign_prefs.find_child("AIAggressiveness", true, false) as OptionButton
    if not check(campaign_aggression != null and not campaign_aggression.disabled,
            "AI aggressiveness could not be changed during the campaign"):
        return
    campaign_aggression.select(0)
    campaign_aggression.item_selected.emit(0)
    campaign_prefs.close()
    var saved_path := ProjectSettings.globalize_path("user://aggression-smoke-%d.c7py" % OS.get_process_id())
    var saved: String = shell.game.save_game(saved_path)
    shell.ai_aggressiveness(true, "balanced")
    var reopened: String = shell.game.load_game(saved_path)
    DirAccess.remove_absolute(saved_path)
    if not check(saved.begins_with("Saved ") and reopened.begins_with("Loaded Python")
            and shell.ai_aggressiveness(true).get("level") == "less",
            "The campaign aggression preset did not survive reloading"):
        return
    shell.show_diplomacy(partner)
    var passage: Button
    for button: Button in shell.native_interface.find_children("*", "Button", true, false):
        if button.text == "Right of Passage":
            passage = button
            break
    if not check(passage != null and not passage.disabled, "Diplomacy did not offer Right of Passage"):
        return
    passage.pressed.emit()
    var access := shell.native_interface.find_child("TreatyKind", true, false) as OptionButton
    if not check(access != null and access.get_item_metadata(access.selected) == "passage",
            "The diplomacy shortcut did not select Right of Passage"):
        return
    shell.native_interface.show_experimental_treaties(partner, "loan")
    var kind := shell.native_interface.find_child("TreatyKind", true, false) as OptionButton
    var fee := shell.native_interface.find_child("TreatyInterest", true, false) as SpinBox
    var quote := shell.native_interface.find_child("TreatyQuote", true, false) as Label
    var sign_button := shell.native_interface.find_child("SignTreaty", true, false) as Button
    if not check(kind != null and kind.get_item_metadata(kind.selected) == "loan" and fee != null and quote != null
            and sign_button != null,
            "The treaty panel is missing the loan controls"):
        return
    var panel: Node = shell.native_interface.find_child("TreatyPanel", true, false)
    if not check(panel != null, "The loan quote action is missing"):
        return
    var stance_shown := false
    for label: Label in shell.native_interface.find_children("*", "Label", true, false):
        if label.text.begins_with("Negotiating stance"):
            stance_shown = true
            break
    if not check(stance_shown, "The treaty panel is missing the leader's negotiating stance"):
        return
    panel.request_quote()
    if not check(not sign_button.disabled and "interest" in quote.text and "per turn" in quote.text,
            "The lender quote did not show signed terms: " + quote.text):
        return
    sign_button.pressed.emit()
    if not check(str(shell.status.text).begins_with("Treaty signed"), "The loan did not sign: " + str(shell.status.text)):
        return
    shell.queue_free()
    await process_frame
    print("Experimental AI smoke passed for No, Yes, a lender quote, and signing the loan.")
    quit()
