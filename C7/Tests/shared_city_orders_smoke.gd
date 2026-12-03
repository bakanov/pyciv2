extends SceneTree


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


func check_starvation(shell: Node, fixture: String) -> bool:
    var game: Node = shell.game
    var error: String = shell.open_campaign(fixture)
    if not check(error.is_empty(), error):
        return false
    shell.selected_city = 0
    shell.show_production()
    var interface: Control = shell.native_interface
    await process_frame
    press_key(KEY_RIGHT)
    if not check(interface.visible and interface.displayed_city == 1, "Right did not switch from Rome to Veii"):
        return false
    press_key(KEY_LEFT)
    if not check(interface.visible and interface.displayed_city == 0, "Left did not switch from Veii to Rome"):
        return false
    var production := interface.find_child("CityChangeProduction", true, false) as Button
    production.pressed.emit()
    await process_frame
    var picker := interface.get_node("CityProductionPopup") as PopupPanel
    press_key(KEY_RIGHT)
    if not check(picker.visible and interface.displayed_city == 0,
            "A city navigation shortcut ran underneath the production picker"):
        return false
    press_key(KEY_ESCAPE)
    await process_frame
    if not check(not is_instance_valid(picker) and interface.visible,
            "Escape did not dismiss only the production picker"):
        return false
    press_key(KEY_ESCAPE)
    if not check(not interface.visible and shell.get_node("CanvasLayer/GameHUD").visible,
            "Escape did not close the city screen and restore the map controls"):
        return false

    var rome: Dictionary = JSON.parse_string(game.city_interface(0))
    var x := int(rome.x)
    var y := int(rome.y)
    var occupied: Dictionary = JSON.parse_string(game.map_context_data(x, y))
    if not check(int(rome.food.consumed) == 3 and int(rome.commerce.maintenance) == 2
            and int(rome.food.surplus) < 0 and int(rome.population) == 1
            and occupied.city.name == "Rome" and not occupied.units.is_empty(),
            "The saved rules did not apply to the starving capital: %s %s" % [rome.food, rome.commerce]):
        return false
    var result: String = game.command("end interactive")
    var notices: String = game.take_turn_notices()
    if not check("Human turn 1 ready" in result and "Rome was lost to starvation." in notices,
            "The starvation loss did not reach the turn report: " + result):
        return false
    var ruins: Dictionary = JSON.parse_string(game.map_context_data(x, y))
    if not check(game.city_interface(0).is_empty() and ruins.city == null and ruins.units.is_empty()
            and "Improvements: Ruins" in ruins.notes,
            "The lost city and garrison remained on the map or failed to leave ruins"):
        return false
    var successor: Dictionary = JSON.parse_string(game.city_interface(1))
    if not check(successor.name == "Veii" and successor.buildings.any(func(building): return building.name == "Palace")
            and int(successor.commerce.maintenance) == 2, "The Palace and its saved upkeep did not transfer to Veii"):
        return false
    game.center_on_capital()
    var map: Node = game.get_node("Map")
    var center: Vector2 = map.tile_screen_position(int(successor.x), int(successor.y))
    if not check(center.is_equal_approx(root.get_visible_rect().get_center()),
            "Center on Capital did not find Veii"):
        return false
    var path: String = shell.campaign_save_path()
    var saved: String = game.save_game(path)
    if not check(saved.begins_with("Saved "), saved):
        return false
    error = shell.open_campaign(path)
    DirAccess.remove_absolute(ProjectSettings.globalize_path(path))
    if not check(error.is_empty() and game.city_interface(0).is_empty()
            and ruins == JSON.parse_string(game.map_context_data(x, y))
            and successor == JSON.parse_string(game.city_interface(1)),
            "Reopening the campaign lost the ruins or the replacement capital: " + error):
        return false
    var capture := OS.get_environment("OPENCIV3_TEST_STARVATION_CAPTURE")
    if not capture.is_empty() and DisplayServer.get_name() != "headless":
        game.center_on_tile(x, y)
        for _frame in 5:
            await process_frame
        await RenderingServer.frame_post_draw
        return check(root.get_texture().get_image().save_png(capture) == OK, "Could not capture the ruins of Rome")
    return true


func run() -> void:
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    shell.start_new_campaign("Rome", "Chieftain")
    var game: Node = shell.game
    var city: Dictionary = JSON.parse_string(game.city_interface(0))
    shell.show_production()
    var interface: Control = shell.native_interface
    if not check(int(city.food.retained) == 0 and interface.find_child("CityFoodStorage", true, false) != null,
            "The starting city's food storage is missing"):
        return
    var original_units: String = game.command("units")
    var abandon := interface.find_child("CityAbandon", true, false) as Button
    abandon.pressed.emit()
    var confirm := interface.get_node("CityAbandonConfirmation") as ConfirmationDialog
    if not check(city.name in confirm.dialog_text and "Units in the city will be lost" in confirm.dialog_text
            and "eliminate your civilization" in confirm.dialog_text, confirm.dialog_text):
        return
    confirm.canceled.emit()
    await process_frame
    if not check(game.command("units") == original_units and not game.city_interface(0).is_empty(),
            "Canceling abandonment changed the campaign"):
        return
    var stale: String = game.command("abandoncity 0 %d" % [int(city.turn) + 1])
    if not check(stale.begins_with("Native command error:") and not game.city_interface(0).is_empty(),
            "A request from the wrong turn changed the city"):
        return
    abandon.pressed.emit()
    confirm = interface.get_node("CityAbandonConfirmation") as ConfirmationDialog
    confirm.confirmed.emit()
    if not check(not interface.visible and shell.get_node("CanvasLayer/GameHUD").visible,
            "The city screen did not return to the map"):
        return
    var state: Dictionary = JSON.parse_string(game.unit_interface())
    if not check(game.city_interface(0).is_empty() and not state.active and int(state.selected) == -1,
            "The last city was not removed, or the defeated player still has an active turn"):
        return
    if not check("0 cities" in game.campaign_status(), "The game status still shows an owned city"):
        return

    var extension := ".c7py" if OS.has_environment("OPENCIV3_REFERENCE_ROOT") else ".c7native"
    var path := "user://city-orders-smoke-%d%s" % [OS.get_process_id(), extension]
    var saved: String = game.save_game(path)
    if not check(saved.begins_with("Saved "), saved):
        return
    var loaded: String = game.load_game(path)
    DirAccess.remove_absolute(ProjectSettings.globalize_path(path))
    if not check(loaded.begins_with("Loaded ") and "0 cities" in game.campaign_status(),
            "Save did not preserve the city removal: %s" % loaded):
        return
    var fixture := OS.get_environment("OPENCIV3_TEST_STARVATION_SAVE")
    if not fixture.is_empty() and not await check_starvation(shell, fixture):
        return
    print("SHARED_CITY_ORDERS PASS")
    quit()
