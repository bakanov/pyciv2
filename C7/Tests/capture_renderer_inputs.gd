extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func capture(shell: Node, city: int) -> Dictionary:
    var game: Node = shell.game
    var inputs: Dictionary = JSON.parse_string(game.debug_render_inputs())
    var city_frame: Array = game.city_map_data(city)
    var management: Variant = JSON.parse_string(game.city_interface(city))
    if not management is Dictionary or city_frame.size() != 4 or city_frame[0].is_empty() or inputs.map.commands.is_empty():
        return {}
    var center: Vector2i = city_frame[2]
    inputs["city"] = {
        "center": [center.x, center.y],
        "commands": Array(city_frame[0]),
        "strings": Array(city_frame[1]),
        "plots": JSON.parse_string(city_frame[3]),
        "management": management,
    }
    shell.refresh_unit_hud()
    var unit := shell.unit_panel.get_node("Unit") as Control
    inputs["hud"] = {
        "unit": unit.get_node("Text").text if unit.visible else "",
        "campaign": shell.unit_panel.get_node("Status").text,
        "orders": shell.unit_status.text,
        "next_turn": shell.next_turn_button.text,
        "next_turn_enabled": not shell.next_turn_button.disabled,
    }
    return inputs


func remove_worker(shell: Node, city: int, opening: Dictionary) -> bool:
    if not check(not opening.is_empty(), "Could not read the initial city before removing a worker"):
        return false
    for resident in opening.city.management.residents:
        if not resident.tile is Array:
            continue
        var tile := Vector2i(int(resident.tile[0]), int(resident.tile[1]))
        shell.open_domestic_city(city)
        shell.work_city_plot(city, tile)
        var data: Dictionary = JSON.parse_string(shell.game.city_interface(city))
        var still_worked: bool = data.residents.any(func(worker): return worker.tile == resident.tile)
        var error: String = shell.city_feedback
        shell.native_interface.close_city()
        return check(not still_worked, "The city did not remove the worker: %s" % error)
    return check(false, "The selected city has no worked plot")


func run() -> void:
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    var game: Node = shell.game
    var save := OS.get_environment("OPENCIV3_TEST_RENDER_SAVE")
    var error: String = shell.start_new_campaign("Rome", "Chieftain") if save.is_empty() else shell.open_campaign(save)
    if not check(error.is_empty(), error):
        return
    shell.set_unit_animations(false)
    var city := OS.get_environment("OPENCIV3_TEST_RENDER_CITY").to_int()
    var map: Node = game.get_node("Map")
    var captures := {}
    await process_frame
    captures["opening"] = capture(shell, city)

    map.pan_by(Vector2(137, -74))
    map.zoom_at(0.7, Vector2(640, 380))
    map.set_map_overlays(true, true)
    await process_frame
    captures["panned and zoomed"] = capture(shell, city)

    if OS.get_environment("OPENCIV3_TEST_RENDER_WORK_PLOT") == "1":
        if not remove_worker(shell, city, captures.opening):
            return
        await process_frame
        captures["after removing a worker"] = capture(shell, city)

    var turns := OS.get_environment("OPENCIV3_TEST_RENDER_TURNS")
    for turn in 2 if turns.is_empty() else turns.to_int():
        var checkpoint := "after 1 turn" if turn == 0 else "after %d turns" % (turn + 1)
        var result: String = game.command("end")
        if not check("Human turn" in result and not result.begins_with("Native command error"),
                "%s: %s" % [checkpoint, result]):
            return
        game.center_on_capital()
        await process_frame
        captures[checkpoint] = capture(shell, city)
    if not check(captures.values().all(func(frame): return not frame.is_empty()), "A renderer capture was empty"):
        return
    var path := OS.get_environment("OPENCIV3_TEST_RENDER_OUTPUT")
    var output := FileAccess.open(path, FileAccess.WRITE)
    if not check(output != null, "Could not open the renderer capture file"):
        return
    output.store_string(JSON.stringify(captures, "", false, true))
    output.close()
    quit()
