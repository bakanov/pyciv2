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


func unit_id(game: Node, name: String) -> int:
    for line in game.command("units").split("\n", false):
        if line.contains(name):
            return int(line.strip_edges().trim_prefix("*").strip_edges().get_slice(" ", 0))
    return -1


func capture(name: String) -> void:
    var destination := OS.get_environment("OPENCIV3_WORKER_CHECK")
    if not destination.is_empty() and DisplayServer.get_name() != "headless":
        RenderingServer.force_draw()
        root.get_texture().get_image().save_png(destination.path_join(name + ".png"))


func target_click(point: Vector2, button := MOUSE_BUTTON_LEFT) -> void:
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = point
        event.global_position = point
        event.button_index = button
        event.pressed = pressed
        root.push_input(event)
        await process_frame


func select_unit(shell: Node, id: int) -> void:
    shell.game.command("select %d" % id)
    shell.refresh_unit_hud()


func watch_worker_sounds(shell: Node) -> Array:
    var samples: Array = []
    var map: Node = shell.game.get_node("Map")
    map.melee_sounds.connect(func(cues: Array):
        for cue in cues:
            var sample := str(cue[0]).get_file().to_lower()
            if not sample.begins_with("work"):
                continue
            var playing: bool = shell.audio_cache.get_children().any(func(player):
                return player is AudioStreamPlayer and player.playing and player.stream is AudioStreamWAV)
            samples.append([sample, Engine.get_process_frames(), playing])
    )
    return samples


func check_job_sound(samples: Array, prefix: String, expected: Array) -> bool:
    if OS.get_environment("OPENCIV3_EXPECT_WORKER_WAV") != "1":
        return true
    var timer := create_timer(2.0)
    var matches := samples.filter(func(row): return row[0].begins_with(prefix))
    while matches.size() < expected.size() and timer.time_left > 0.0:
        await process_frame
        matches = samples.filter(func(row): return row[0].begins_with(prefix))
    var names := matches.map(func(row): return row[0])
    if not check(names == expected and matches.all(func(row): return row[2]),
            "The original worker WAV samples did not play in order: " + str(matches)):
        return false
    return check(matches.front()[1] < matches.back()[1], "The AMB samples were played at the same time")


func unit_animation_key(game: Node, id: int) -> String:
    var inputs: Dictionary = JSON.parse_string(game.debug_render_inputs()).map
    for offset in range(0, inputs.commands.size(), 16):
        if int(inputs.commands[offset]) == 1 and int(inputs.commands[offset + 12]) == id:
            if inputs.commands[offset + 15] > 0.5:
                return str(inputs.strings[int(inputs.commands[offset + 9])])
            break
    return ""


func worker_pixels(region: Rect2i) -> PackedByteArray:
    await RenderingServer.frame_post_draw
    return root.get_texture().get_image().get_region(region).get_data()


func check_worker_animation(shell: Node, worker: int, point: Vector2i) -> bool:
    var game: Node = shell.game
    var key := unit_animation_key(game, worker)
    if not check("irrigate" in key.to_lower(), "The assigned worker has no irrigation animation: " + key):
        return false
    var map: Node = game.get_node("Map")
    if not check(not map.movement_playing() and not shell.next_turn_button.disabled,
            "The worker loop blocked orders or turn advancement"):
        return false
    if DisplayServer.get_name() == "headless":
        return true
    var center: Vector2 = map.tile_screen_position(point.x, point.y)
    var region := Rect2i(Vector2i(center) - Vector2i(44, 58), Vector2i(88, 85))
    var first := await worker_pixels(region)
    var animated := false
    for _frame in range(12):
        var current := await worker_pixels(region)
        if current != first:
            animated = true
            break
    if not check(animated, "The working sprite did not advance to another frame"):
        return false
    capture("worker-animation")
    shell.set_unit_animations(false)
    var still := await worker_pixels(region)
    for _frame in range(4):
        if not check(await worker_pixels(region) == still, "The worker animated with animations disabled"):
            return false
    capture("worker-static")
    shell.set_unit_animations(true)
    return true


func complete_road(shell: Node, worker: int, point: Vector2i) -> bool:
    var game: Node = shell.game
    var map := game.get_node("Map")
    map.set_animations_enabled(false)
    game.command("end")
    select_unit(shell, worker)
    var event := InputEventKey.new()
    event.keycode = KEY_R
    event.pressed = true
    root.push_input(event)
    await settle()
    var road_built := false
    for attempt in range(7):
        var tile: Dictionary = JSON.parse_string(game.map_context_data(point.x, point.y))
        if str(tile.notes).contains("Road"):
            road_built = true
            break
        game.command("end")
    map.set_animations_enabled(true)
    return check(road_built, "The road order did not complete across turns")


func check_forest_award(shell: Node, path: String, samples: Array) -> bool:
    var error: String = shell.open_campaign(path)
    if not check(error.is_empty(), error):
        return false
    var game: Node = shell.game
    select_unit(shell, unit_id(game, "Worker"))
    var point := Vector2i(int(shell.unit_data.x), int(shell.unit_data.y))
    var before: Dictionary = JSON.parse_string(game.city_interface(0))
    var panel: Control = shell.native_interface
    shell.unit_buttons.work.pressed.emit()
    var data: Dictionary = JSON.parse_string(game.advisor_interface("worker-orders", ""))
    var clear := -1
    for job in data.orders:
        if job[3] == "ClearForest":
            clear = int(job[0])
    var button := panel.find_child("WorkerJob_%d" % clear, true, false) as Button
    if not check(button != null, "The forest clear order is missing"):
        return false
    button.pressed.emit()
    await settle()
    var after: Dictionary = JSON.parse_string(game.city_interface(0))
    var terrain: Dictionary = JSON.parse_string(game.map_context_data(point.x, point.y))
    var notices := get_nodes_in_group("campaign_map_notices")
    var message := "Clearing forest added 10 shields to Rome."
    if not check(not panel.visible and int(after.production.stored) == int(before.production.stored) + 10
            and terrain.overlay != "Forest", "Clearing the forest did not credit Rome immediately"):
        return false
    if not check(notices.size() == 1 and notices[0].text == message and shell.turn_report_lines.has(message),
            "The immediate forest award did not reach the map and turn report"):
        return false
    var center: Vector2 = game.get_node("Map").tile_screen_position(int(after.x), int(after.y))
    var notice := notices[0] as Label
    if not check(notice.is_visible_in_tree() and absf(notice.get_global_rect().get_center().x - center.x) <= 1.0,
            "The forest award did not appear over the city receiving the shields"):
        return false
    capture("forest-award")
    if not await check_job_sound(samples, "workforest", ["workforestgrunt.wav", "workforestaxe.wav", "workforestleaves.wav"]):
        return false
    var animate_units: bool = shell.animate_units
    shell.set_unit_animations(false)
    shell.commit_end_turn()
    await settle()
    shell.set_unit_animations(animate_units)
    if not check(shell.turn_report.count(message) == 1, "The Turn Report should record the forest award once"):
        return false
    print("SHARED_FOREST_AWARD PASS")
    return true


func check_mounted_settler(shell: Node, path: String) -> bool:
    var error: String = shell.open_campaign(path)
    if not check(error.is_empty(), error):
        return false
    var game: Node = shell.game
    var settler := unit_id(game, "Mounted Settler Fixture")
    if not check(settler >= 0, "Missing mounted settler"):
        return false
    select_unit(shell, settler)
    var map: Node = game.get_node("Map")
    var samples: Array = []
    var record_sample := func(cues: Array):
        for cue in cues:
            var sample := str(cue[0]).to_lower()
            if sample.get_file() == "settlerbuild.wav":
                var playing: bool = shell.audio_cache.get_children().any(func(player):
                    return player is AudioStreamPlayer and player.playing and player.stream is AudioStreamWAV)
                samples.append([sample, playing])
    map.melee_sounds.connect(record_sample)
    shell.request_found_city()
    var confirm := shell.native_interface.find_child("ConfirmUnitOrder", true, false) as Button
    if not check(confirm != null, "Missing mounted-settler founding confirmation"):
        return false
    confirm.pressed.emit()
    var timer := create_timer(6.0)
    while samples.is_empty() and timer.time_left > 0.0:
        await process_frame
    map.melee_sounds.disconnect(record_sample)
    if not check(samples.size() == 1 and samples[0][0].contains("/mounted settler/") and samples[0][1],
            "The shared founding animation did not play the mounted settler WAV: " + str(samples)):
        return false
    while map.movement_playing() and timer.time_left > 0.0:
        await process_frame
    print("SHARED_MOUNTED_SETTLER_WAV PASS")
    return true


func run() -> void:
    root.size = Vector2i(1152, 768)
    var path := OS.get_environment("OPENCIV3_TEST_WORKER")
    var forest_path := OS.get_environment("OPENCIV3_TEST_FOREST")
    var settler_path := OS.get_environment("OPENCIV3_TEST_MOUNTED_SETTLER_SAVE")
    if not check(FileAccess.file_exists(path) or FileAccess.file_exists(forest_path) or FileAccess.file_exists(settler_path),
            "Select a worker-order, forest-clear, or mounted-settler fixture"):
        return
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    if not settler_path.is_empty() and not await check_mounted_settler(shell, settler_path):
        return
    var samples := watch_worker_sounds(shell)
    if not forest_path.is_empty() and not await check_forest_award(shell, forest_path, samples):
        return
    if path.is_empty():
        quit()
        return
    var error: String = shell.open_campaign(path)
    if not check(error.is_empty(), error):
        return
    var game: Node = shell.game
    var ui: Control = shell.native_interface
    var worker := unit_id(game, "Worker")
    var settler := unit_id(game, "Founding Settler")
    var spare := unit_id(game, "Spare Warrior")
    if not check(worker >= 0 and settler >= 0 and spare >= 0, "Missing test units"):
        return
    select_unit(shell, worker)
    var worker_position := Vector2i(int(shell.unit_data.x), int(shell.unit_data.y))
    shell.unit_buttons.work.pressed.emit()
    await settle()
    var jobs: Dictionary = JSON.parse_string(game.advisor_interface("worker-orders", ""))
    var irrigate := -1
    for job in jobs.orders:
        if job[3] == "Irrigate":
            irrigate = int(job[0])
    var option := ui.find_child("WorkerJob_%d" % irrigate, true, false) as Button
    if not check(option != null and "turn" in option.text and option.icon != null,
            "The available job must show its duration and original icon"):
        return
    capture("worker-orders")
    ui.hide()
    var shortcut := shell.find_child("WorkerShortcut_%d" % irrigate, true, false) as TextureButton
    if not check(shortcut != null and shortcut.is_visible_in_tree() and not shortcut.disabled
            and shortcut.texture_normal == option.icon and "turn" in shortcut.tooltip_text,
            "The available irrigation order is missing its original direct HUD control"):
        return
    root.size = Vector2i(640, 420)
    await settle()
    var bar := shell.get_node("CanvasLayer/GameHUD/UnitOrderBar") as Control
    if not check(bar.get_global_rect().encloses(shortcut.get_global_rect())
            and root.get_visible_rect().encloses(bar.get_global_rect()),
            "Worker shortcuts escaped the order bar at compact width"):
        return
    capture("worker-shortcuts-compact")
    root.size = Vector2i(1152, 768)
    await settle()
    capture("worker-shortcuts")
    await target_click(shortcut.get_global_rect().get_center())
    await settle()
    var menu := ui.get_node("MenuFrame")
    if not check(menu.find_child("MenuTitle", true, false).text == "Replace Improvement", "The mine replacement was not confirmed"):
        return
    root.size = Vector2i(640, 420)
    await settle()
    var frame := menu.get_node("Frame") as Control
    var footer := menu.find_child("Footer", true, false) as Control
    if not check(root.get_visible_rect().encloses(frame.get_global_rect())
            and frame.get_global_rect().encloses(footer.get_global_rect()), "The confirmation buttons escaped the frame"):
        return
    if not check(root.get_visible_rect().encloses(shell.next_turn_button.get_global_rect()),
            "Next Turn left the viewport at compact width"):
        return
    capture("improvement-confirmation")
    ui.find_child("CancelUnitOrder", true, false).pressed.emit()
    root.size = Vector2i(1152, 768)
    await settle()
    var work_state: Dictionary = JSON.parse_string(game.unit_interface())
    if not check(int(work_state.selected) == worker and str(work_state.worker_job).is_empty(), "Canceling replaced the mine"):
        return
    ui.request_unit_order("work", irrigate)
    ui.find_child("ConfirmUnitOrder", true, false).pressed.emit()
    await settle()
    if not check(shell.find_child("WorkerShortcut_%d" % irrigate, true, false) == null,
            "The irrigation shortcut remained available while the worker was irrigating"):
        return
    if not await check_job_sound(samples, "workirrigate", ["workirrigatehoe1.wav", "workirrigatehoe2.wav"]):
        return
    var malformed: String = game.command("unit-order stop -1 obsolete")
    if not check("error:" in malformed, "An outdated stop-work confirmation was accepted"):
        return
    game.center_on_tile(worker_position.x, worker_position.y)
    await settle()
    if not await check_worker_animation(shell, worker, worker_position):
        return
    await target_click(root.get_visible_rect().get_center(), MOUSE_BUTTON_RIGHT)
    var stack_menu: PopupMenu = shell.map_context.menu
    var activate := -1
    for index in stack_menu.item_count:
        if stack_menu.get_item_text(index).begins_with("Activate Worker") and not stack_menu.is_item_disabled(index):
            activate = stack_menu.get_item_id(index)
            break
    if not check(stack_menu.visible and activate >= 0, "The working unit was absent from the stack menu"):
        return
    stack_menu.hide()
    stack_menu.id_pressed.emit(activate)
    await settle()
    var title := ui.find_child("MenuTitle", true, false) as Label
    if not check(ui.visible and title != null and title.text == "Stop Work",
            "Activating a working unit from the stack menu did not offer to stop the job"):
        return
    capture("stack-stop-work")
    ui.find_child("CancelUnitOrder", true, false).pressed.emit()
    await settle()
    var still_working: Dictionary = JSON.parse_string(game.unit_interface())
    if not check(int(still_working.selected) == worker and not str(still_working.worker_job).is_empty(),
            "Canceling the stack menu confirmation did not preserve the worker's assignment"):
        return
    await target_click(root.get_visible_rect().get_center())
    var selected: Dictionary = JSON.parse_string(game.unit_interface())
    if not check(int(selected.selected) == worker and not str(selected.worker_job).is_empty(),
            "The work assignment or selected worker was lost"):
        return
    if not check(ui.visible and ui.find_child("MenuTitle", true, false).text == "Stop Work",
            "Selecting an assigned worker did not offer to stop the job"):
        return
    ui.find_child("ConfirmUnitOrder", true, false).pressed.emit()
    select_unit(shell, worker)
    var stopped: Dictionary = JSON.parse_string(game.unit_interface())
    if not check(str(stopped.worker_job).is_empty() and float(stopped.moves) == 0.0, "Stopping work changed the movement allowance"):
        return
    if not check(unit_animation_key(game, worker).is_empty(), "A stopped worker kept its irrigation animation"):
        return

    if not await complete_road(shell, worker, worker_position):
        return
    if not check(samples.all(func(row): return not row[0].begins_with("workroad")),
            "Road-building sounds played with unit animations disabled"):
        return
    select_unit(shell, settler)
    var settlement := [shell.unit_data.x, shell.unit_data.y]
    var capital: Dictionary = JSON.parse_string(game.city_interface(0))
    if not check(capital.residents[0].tile == settlement, "The settler did not start on a worked plot"):
        return
    shell.unit_buttons.found.pressed.emit()
    await settle()
    var name_input := ui.find_child("FoundCityName", true, false) as LineEdit
    if not check(name_input != null and not name_input.text.is_empty(), "The city name was not suggested"):
        return
    var city_name := "Nova  Roma 世界"
    name_input.text = city_name
    ui.find_child("ConfirmUnitOrder", true, false).pressed.emit()
    if not check(game.get_node("Map").movement_playing(), "The original city-founding animation did not start"):
        return
    var deadline := Time.get_ticks_msec() + 22000
    while ui.find_child("CityCards", true, false) == null and Time.get_ticks_msec() < deadline:
        await process_frame
    if not check(city_name in game.command("cities"), "The city was not founded with its full name"):
        return
    if not check(ui.find_child("CityCards", true, false) != null,
            "The city screen did not open. Animation playing: " + str(game.get_node("Map").movement_playing())):
        return
    capital = JSON.parse_string(game.city_interface(0))
    if not check(capital.residents[0].tile is Array and capital.residents[0].tile != settlement,
            "The capital kept working the new city's center"):
        return
    await settle()
    capture("founding-city")
    ui.close_city()

    select_unit(shell, spare)
    var quote: Dictionary = JSON.parse_string(game.advisor_interface("unit-order", "disband -1"))
    var before: Dictionary = JSON.parse_string(game.city_interface(0))
    if not check(int(quote.shields) > 0, "The disband quote is missing the city shield reward"):
        return
    shell.unit_buttons.disband.pressed.emit()
    await settle()
    ui.find_child("CancelUnitOrder", true, false).pressed.emit()
    if not check(unit_id(game, "Spare Warrior") == spare, "Canceling disband removed the unit"):
        return
    shell.unit_buttons.disband.pressed.emit()
    ui.find_child("ConfirmUnitOrder", true, false).pressed.emit()
    if not check(game.get_node("Map").movement_playing(), "The original disband animation did not start"):
        return
    var disband_deadline := Time.get_ticks_msec() + 22000
    while game.get_node("Map").movement_playing() and Time.get_ticks_msec() < disband_deadline:
        await process_frame
    if not check(not game.get_node("Map").movement_playing(), "The disband animation did not finish"):
        return
    var after: Dictionary = JSON.parse_string(game.city_interface(0))
    if not check(unit_id(game, "Spare Warrior") == -1 and int(after.production.stored) ==
            int(before.production.stored) + int(quote.shields), "Disband did not remove the unit and credit the city"):
        return
    var extension := ".c7py" if OS.has_environment("OPENCIV3_REFERENCE_ROOT") else ".c7native"
    var saved := "user://worker-orders" + extension
    var message: String = game.save_game(saved)
    if not check(message.begins_with("Saved "), message):
        return
    message = game.load_game(saved)
    if not check(message.begins_with("Loaded ") and city_name in game.command("cities"),
            "The city or worker order changed on save and reload: " + message):
        return
    var audio_deadline := Time.get_ticks_msec() + 3000
    while shell.audio_cache.get_child_count() > 0 and Time.get_ticks_msec() < audio_deadline:
        await process_frame
    print("SHARED_WORKER_ORDERS ", city_name, " ", int(quote.shields))
    quit()
