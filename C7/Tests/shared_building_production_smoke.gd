extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func city_data(game: Node) -> Dictionary:
    return JSON.parse_string(game.city_interface(0))


func advance_turn(game: Node, turn: int) -> bool:
    var result: String = game.command("end interactive")
    return check("Human turn %d ready" % turn in result, result)


func scheduled_turns(city: Dictionary, unit: String) -> int:
    for building in city.buildings:
        if building.get("unit", "") == unit and building.get("unit_turns") != null:
            return int(building.unit_turns)
    return -1


func check_scheduled_units(shell: Node, fixtures: String) -> bool:
    var game: Node = shell.game
    var error: String = shell.open_campaign(fixtures.path_join("scheduled.c7py"))
    if not check(error.is_empty(), error):
        return false
    var starting := city_data(game)
    if not advance_turn(game, 1):
        return false
    var due := city_data(game)
    if not check(scheduled_turns(starting, "Ancient Cavalry") == 2 and scheduled_turns(starting, "Crusader") == 2
            and scheduled_turns(due, "Ancient Cavalry") == 1 and scheduled_turns(due, "Crusader") == 1,
            "The scheduled production timers did not advance"):
        return false
    shell.show_production()
    await process_frame
    var inventory := shell.native_interface.find_child("CityInventory", true, false) as ItemList
    var tooltips := PackedStringArray()
    for item in inventory.item_count:
        tooltips.append(inventory.get_item_tooltip(item))
    var text := "\n".join(tooltips)
    if not check("Next Ancient Cavalry in 1 turn" in text and "Next Crusader in 1 turn" in text,
            "The improvement tooltips did not show the scheduled production"):
        return false
    shell.native_interface.close_city()
    var path: String = shell.campaign_save_path()
    var saved: String = game.save_game(path)
    if not check(saved.begins_with("Saved "), saved):
        return false
    error = shell.open_campaign(path)
    DirAccess.remove_absolute(ProjectSettings.globalize_path(path))
    if not check(error.is_empty() and city_data(game).buildings == due.buildings,
            "Reloading the campaign lost one of its production timers: " + error):
        return false
    if not advance_turn(game, 2):
        return false
    var produced := city_data(game)
    var units: String = game.command("units")
    var cavalry := Array(units.split("\n")).filter(func(row): return "Ancient Cavalry" in row)
    var crusaders := Array(units.split("\n")).filter(func(row): return "Crusader" in row)
    if not check(cavalry.size() == 1 and crusaders.size() == 1, "The wonders did not generate both scheduled units"):
        return false
    var cavalry_id: String = cavalry[0].strip_edges().trim_prefix("*").strip_edges().get_slice(" ", 0)
    var crusader_id: String = crusaders[0].strip_edges().trim_prefix("*").strip_edges().get_slice(" ", 0)
    if not check(cavalry_id.is_valid_int() and crusader_id.is_valid_int() and cavalry_id != crusader_id
            and produced.garrison.any(func(unit): return unit.name == "Ancient Cavalry")
            and produced.garrison.any(func(unit): return unit.name == "Crusader")
            and scheduled_turns(produced, "Ancient Cavalry") == 5 and scheduled_turns(produced, "Crusader") == 5,
            "The wonders did not generate distinct units in Rome and reset both timers to five turns"):
        return false
    var capture := OS.get_environment("OPENCIV3_TEST_BUILDING_CAPTURE")
    if not capture.is_empty() and DisplayServer.get_name() != "headless":
        shell.show_production()
        for _frame in 5:
            await process_frame
        await RenderingServer.frame_post_draw
        var output := capture.get_basename() + "-scheduled.png"
        return check(root.get_texture().get_image().save_png(output) == OK, "Could not capture the new garrison")
    return true


func run() -> void:
    var fixtures := OS.get_environment("OPENCIV3_TEST_BUILDING_PRODUCTION")
    if not check(FileAccess.file_exists(fixtures.path_join("wonder.c7py")), "Generate the building production fixtures first"):
        return
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    var game: Node = shell.game
    var error: String = shell.open_campaign(fixtures.path_join("wonder.c7py"))
    if not check(error.is_empty(), error):
        return
    var before := city_data(game)
    if not advance_turn(game, 1):
        return
    var saving := city_data(game)
    if not check(saving.production.name == "The Great Wall"
            and int(saving.production.stored) == int(before.production.stored + before.production.useful)
            and int(saving.production.turns) == 1, "The Great Wall did not bank the first turn's shields"):
        return
    if not advance_turn(game, 2):
        return
    var completed := city_data(game)
    var notices: String = game.take_turn_notices()
    if not check(completed.buildings.any(func(building): return building.name == "The Great Wall")
            and completed.production.name != "The Great Wall" and int(completed.production.stored) == 0
            and int(completed.production.useful) > int(before.production.useful)
            and "Your civilization has entered a Golden Age." in notices,
            "The completed wonder did not update inventory, production, yields, and the Golden Age notice"):
        return
    var save_path: String = shell.campaign_save_path()
    var saved: String = game.save_game(save_path)
    if not check(saved.begins_with("Saved "), saved):
        return
    error = shell.open_campaign(save_path)
    DirAccess.remove_absolute(ProjectSettings.globalize_path(save_path))
    if not check(error.is_empty() and city_data(game) == completed,
            "Reopening the campaign lost the wonder or its yields: " + error):
        return
    var capture := OS.get_environment("OPENCIV3_TEST_BUILDING_CAPTURE")
    if not capture.is_empty() and DisplayServer.get_name() != "headless":
        shell.show_production()
        for _frame in 5:
            await process_frame
        await RenderingServer.frame_post_draw
        if not check(root.get_texture().get_image().save_png(capture) == OK, "Could not capture the completed wonder"):
            return
    error = shell.open_campaign(fixtures.path_join("expiry.c7py"))
    if not check(error.is_empty(), error):
        return
    var active := city_data(game)
    if not advance_turn(game, 1):
        return
    var expired := city_data(game)
    if not check(int(expired.production.stored) == int(active.production.useful)
            and int(expired.production.useful) < int(active.production.useful)
            and int(expired.commerce.beakers) < int(active.commerce.beakers),
            "The last Golden Age turn did not award its yields before expiring"):
        return
    if not await check_scheduled_units(shell, fixtures):
        return
    print("SHARED_BUILDING_PRODUCTION PASS")
    quit()
