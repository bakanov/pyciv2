extends SceneTree
# Use make_village_fixture.py to supply the starting position and settler IDs.

var shell: Node
var ui: Control


func _initialize() -> void: run.call_deferred()


func check(ok: bool, message: String) -> bool:
    if not ok:
        push_error(message)
        quit(1)
    return ok


func frames(n := 3) -> void:
    for _i in n: await process_frame


func city(city_id: int) -> Dictionary:
    return JSON.parse_string(shell.game.city_interface(city_id))


func check_starting_borders(city_id: int, expanded: bool) -> bool:
    var details := city(city_id)
    var frame: Array = shell.game.city_map_data(city_id)
    if not check(frame.size() == 4, "Missing village map data"): return false
    var plots: Array = JSON.parse_string(frame[3])[4]
    # This second-ring plot is unclaimed before founding at either fixture site.
    var claimed := plots.any(func(plot: Array) -> bool:
        return int(plot[0]) == int(details.x) + 1 and int(plot[1]) == int(details.y) + 3)
    return check(claimed == expanded and int(details.culture_target) == (100 if expanded else 10),
        "Incorrect starting border or culture target for " + str(details.name))


func found_village(settler: int, city_id: int, village_name: String) -> bool:
    shell.game.command("select %d" % settler)
    shell.refresh_unit_hud()
    var found := shell.find_child("FoundCity", true, false) as Button
    if not check(found != null and found.text == "Found Village" and not found.disabled,
            "The settler did not offer to found a village"): return false
    found.pressed.emit()
    await frames()
    var field := ui.find_child("FoundCityName", true, false) as LineEdit
    var confirm := ui.find_child("ConfirmUnitOrder", true, false) as Button
    if not check(field != null and confirm != null, "The village founding dialog did not open"): return false
    field.text = village_name
    confirm.pressed.emit()
    await frames(6)
    var details := city(city_id)
    if not check(details.name == village_name and details.is_village and int(details.population) == 1
        and int(details.food.village_limit) == 3 and details.production.name == "Wealth"
        and int(details.production.gross) == 0 and int(details.commerce.beakers) == 0
        and int(details.commerce.wealth) == 1
        and details.production_choices.size() == 1 and details.production_choices[0].kind == "wealth",
        "The village did not appear with gold, zero shields and science, and a three-citizen limit"): return false
    return check_starting_borders(city_id, true)


func save_and_reload() -> bool:
    var suffix := ".c7py" if OS.has_environment("OPENCIV3_REFERENCE_ROOT") else ".c7s"
    var path := "user://village-smoke-%d%s" % [OS.get_process_id(), suffix]
    var saved: String = shell.game.save_game(path)
    if not check(saved.begins_with("Saved"), saved): return false
    return check(shell.open_campaign(path).is_empty(), "The village save could not be reloaded")


func run() -> void:
    root.size = Vector2i(1050, 720)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    shell = current_scene
    ui = shell.native_interface
    var path := OS.get_environment("OPENCIV3_TEST_VILLAGE_SAVE")
    var city_id := int(OS.get_environment("OPENCIV3_TEST_VILLAGE_CITY"))
    var first := int(OS.get_environment("OPENCIV3_TEST_VILLAGE_SETTLER"))
    var opened: String = shell.open_campaign(path)
    if not check(opened.is_empty(), opened): return
    shell.set_unit_animations(false)
    await frames()
    if not await found_village(first, city_id, "Alba"): return
    shell.open_domestic_city(city_id)
    await frames()
    var screenshot := OS.get_environment("OPENCIV3_TEST_VILLAGE_SCREENSHOT")
    if not screenshot.is_empty() and DisplayServer.get_name() != "headless":
        await RenderingServer.frame_post_draw
        if not check(root.get_texture().get_image().save_png(screenshot) == OK, "Could not capture village screen"): return
    if not save_and_reload() or not check(city(city_id).is_village, "The village changed type after reload") \
            or not check_starting_borders(city_id, true): return

    var legacy := OS.get_environment("OPENCIV3_TEST_LEGACY_VILLAGE_SAVE")
    if not legacy.is_empty():
        var old_open: String = shell.open_campaign(legacy)
        if not check(old_open.is_empty(), old_open): return
        if not check(city(city_id).name == "Legacy Colony" and not city(city_id).is_village,
                "An older checkpoint changed a previously founded city into a village"): return
        if not check_starting_borders(city_id, false): return
        var second := int(OS.get_environment("OPENCIV3_TEST_SECOND_SETTLER"))
        if not await found_village(second, city_id + 1, "After the Upgrade"): return
        if not save_and_reload() or not check(not city(city_id).is_village and city(city_id + 1).is_village,
                "The replay changed one of the settlement types after the upgrade"): return
    var old_economy := OS.get_environment("OPENCIV3_TEST_LEGACY_VILLAGE_ECONOMY")
    if not old_economy.is_empty():
        var old_open: String = shell.open_campaign(old_economy)
        if not check(old_open.is_empty(), old_open): return
        var existing := city(city_id)
        if not check(existing.residents[0].name == "Scientist" and int(existing.commerce.beakers) == 0,
                "The older assignment must replay before the new economy takes effect"): return
        if not save_and_reload() or not check(city(city_id).residents[0].name == "Scientist"
                and int(city(city_id).commerce.beakers) == 0, "The old assignment changed on resave"): return
    var old_borders := OS.get_environment("OPENCIV3_TEST_LEGACY_VILLAGE_BORDERS")
    if not old_borders.is_empty():
        var old_open: String = shell.open_campaign(old_borders)
        if not check(old_open.is_empty(), old_open) or not check_starting_borders(city_id, false): return
        var second := int(OS.get_environment("OPENCIV3_TEST_SECOND_SETTLER"))
        if not await found_village(second, city_id + 1, "After the Border Upgrade"): return
        if not save_and_reload() or not check_starting_borders(city_id, false) \
                or not check_starting_borders(city_id + 1, true): return
    print("Village economy, starting territory, and legacy save replay verified.")
    quit()
