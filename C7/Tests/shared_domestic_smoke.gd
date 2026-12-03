extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func settle() -> void:
    for frame in range(5):
        await process_frame


func capture(name: String) -> void:
    var destination := OS.get_environment("OPENCIV3_DOMESTIC_CHECK")
    if not destination.is_empty() and DisplayServer.get_name() != "headless":
        RenderingServer.force_draw()
        root.get_texture().get_image().save_png(destination.path_join(name + ".png"))


func run() -> void:
    root.size = Vector2i(1152, 768)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    var fixture := OS.get_environment("OPENCIV3_TEST_DOMESTIC")
    if fixture.is_empty():
        shell.start_new_campaign("Rome", "Chieftain")
    else:
        var error: String = shell.open_campaign(fixture)
        if not check(error.is_empty(), error):
            return
    shell.show_economy()
    await settle()
    var ui: Control = shell.native_interface
    var before: Dictionary = shell.domestic_data()
    if not check(before.cities.size() == 1 and before.cities[0].name == "Rome", str(before)):
        return
    var table := ui.find_child("DomesticCityTable", true, false) as GridContainer
    if not check(table != null and table.get_child_count() == 20
            and ui.find_child("DomesticPortrait", true, false) != null, "The domestic report lost its table or advisor art"):
        return
    capture("domestic-desktop")
    var science := ui.find_child("ScienceRate", true, false) as HSlider
    var luxury := ui.find_child("LuxuryRate", true, false) as HSlider
    root.size = Vector2i(400, 420)
    await settle()
    var compact_body := ui.find_child("BodyScroll", true, false) as ScrollContainer
    if not check(science.size.x >= 96.0 and luxury.size.x >= 96.0
            and compact_body.get_global_rect().encloses(science.get_global_rect())
            and compact_body.get_global_rect().encloses(luxury.get_global_rect()),
            "The spending sliders did not fit at compact width: %s and %s" % [science.size, luxury.size]):
        return
    capture("domestic-compact")
    var track := luxury.get_global_rect()
    var point := Vector2(track.position.x + track.size.x * 0.6, track.get_center().y)
    for pressed in [true, false]:
        var click := InputEventMouseButton.new()
        click.position = point
        click.global_position = point
        click.button_index = MOUSE_BUTTON_LEFT
        click.pressed = pressed
        root.push_input(click, true)
        await process_frame
    if not check(luxury.value == 6, "Clicking the compact luxury slider did not set it to 60%%: %s" % luxury.value):
        return
    science.value = 7
    var after: Dictionary = shell.domestic_data()
    if not check(int(after.science) == 7 and int(after.luxury) == 3 and int(after.tax) == 0
            and luxury.value == 3, "The sliders failed to keep spending within 100%: " + str(after)):
        return
    ui.find_child("LessScience", true, false).pressed.emit()
    var stepped: Dictionary = shell.domestic_data()
    if not check(science.value == 6 and int(stepped.tax) == 1, "The science step button did not update taxes"):
        return
    var stale: String = shell.domestic_command("domestic-spending %d 7 3 science 2" % int(before.turn))
    if not check("Spending rates changed" in stale and science.value == 6, "An obsolete slider value changed spending"):
        return
    root.size = Vector2i(1152, 768)
    await settle()
    var overview := ui.find_child("DomesticOverview", true, false) as BoxContainer
    if not check(overview != null and not overview.vertical and science.value == 6 and luxury.value == 3,
            "Widening the advisor did not restore the side-by-side layout and keep spending"):
        return
    root.size = Vector2i(640, 420)
    await settle()
    var frame := ui.find_child("Frame", true, false) as Control
    var footer := ui.find_child("Footer", true, false) as Control
    var body := ui.find_child("BodyScroll", true, false) as ScrollContainer
    if not check(root.get_visible_rect().encloses(frame.get_global_rect())
            and frame.get_global_rect().encloses(footer.get_global_rect()) and body.get_v_scroll_bar().visible,
            "The narrow Domestic Advisor left the viewport"):
        return
    capture("domestic-narrow")
    var city := ui.find_child("DomesticCity_%d" % int(before.cities[0].id), true, false) as Button
    city.pressed.emit()
    await settle()
    if not check(int(shell.selected_city) == int(before.cities[0].id)
            and ui.find_child("CityCards", true, false) != null, "Clicking Rome did not open the city screen"):
        return
    ui.close_city()
    if not fixture.is_empty() and not await verify_government(shell, before):
        return
    print("SHARED_DOMESTIC ", stepped.science, " ", stepped.luxury, " ", stepped.tax, " ", stepped.net)
    quit()


func verify_government(shell: Node, before: Dictionary) -> bool:
    shell.show_economy()
    await settle()
    var ui: Control = shell.native_interface
    var government := ui.find_child("DomesticGovernment", true, false) as Button
    if not check(not government.disabled, "No alternative government is offered"):
        return false
    government.pressed.emit()
    await settle()
    var revolution := ui.find_child("DomesticRevolution", true, false) as ConfirmationDialog
    if not check(revolution != null and revolution.visible, "The revolution confirmation is missing"):
        return false
    revolution.confirmed.emit()
    await settle()
    var anarchy: Dictionary = shell.domestic_data()
    if not check(anarchy.transition and int(anarchy.anarchy_left) > 0, "The revolution did not enter anarchy"):
        return false
    var early: String = shell.domestic_command("domestic-government %d %d" %
        [int(anarchy.turn), int(anarchy.governments[0][0])])
    if not check("The revolution has not finished" in early, early):
        return false
    ui.hide()
    for turn in range(int(anarchy.anarchy_left)):
        var outcome: String = shell.game.command("end")
        if not check(not " error:" in outcome, outcome):
            return false
    var blocked := "user://blocked-government-autosave-%d" % OS.get_process_id()
    var blocker := FileAccess.open(blocked, FileAccess.WRITE)
    if not check(blocker != null, "Could not create the file blocking the autosave directory"):
        return false
    blocker.close()
    shell.preferences.set_value("game", "autosave_count", 1)
    shell.autosaves.folder = ProjectSettings.globalize_path(blocked)
    # Refresh the HUD from the same authoritative turn snapshot used by ordinary end turns.
    shell.refresh_unit_hud()
    shell.prepare_human_turn()
    await settle()
    DirAccess.remove_absolute(blocked)
    if not check(shell.hud_status.text.begins_with("Autosave failed:") and not shell.file_error.visible,
            "An autosave failure blocked turn-start government selection"):
        return false
    var dialog := ui.find_child("DomesticGovernmentChoice", true, false) as ConfirmationDialog
    if not check(dialog != null and dialog.visible, "The ready government choice did not prompt at turn start"):
        return false
    var options := dialog.get_node("GovernmentChoices") as OptionButton
    for index in options.item_count:
        if options.get_item_text(index) != before.government:
            options.select(index)
            break
    var selected := options.text
    dialog.confirmed.emit()
    await settle()
    var final: Dictionary = shell.domestic_data()
    if not check(not final.transition and final.government == selected and selected != before.government,
            "The government selection did not take effect"):
        return false
    var extension := ".c7py" if OS.has_environment("OPENCIV3_REFERENCE_ROOT") else ".c7native"
    var saved := "user://domestic-test" + extension
    var message: String = shell.game.save_game(saved)
    if not check(message.begins_with("Saved "), message):
        return false
    message = shell.game.load_game(saved)
    var restored: Dictionary = shell.domestic_data()
    return check(message.begins_with("Loaded ") and restored.get("government") == selected,
        "Government changed after reloading the campaign: " + message)
