extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func row_id(game: Node, command: String, name: String) -> int:
    for line in game.command(command).split("\n", false):
        if line.contains(name):
            return int(line.strip_edges().trim_prefix("*").strip_edges().get_slice(" ", 0))
    return -1


func open_action(shell: Node, unit: int, name: String) -> Button:
    shell.game.command("select %d" % unit)
    shell.refresh_unit_hud()
    shell.unit_buttons.special.pressed.emit()
    for frame in range(5):
        await process_frame
    return shell.native_interface.find_child(name + "Order", true, false) as Button


func unit_at(game: Node, x: int, y: int, id: int) -> Dictionary:
    var tile: Dictionary = JSON.parse_string(game.map_context_data(x, y))
    for unit in tile.units:
        if int(unit.id) == id:
            return unit
    return {}


func checkpoint(game: Node, label: String) -> bool:
    var extension := ".c7py" if OS.has_environment("OPENCIV3_REFERENCE_ROOT") else ".c7native"
    var saved := "user://special-orders-" + label + extension
    var message: String = game.save_game(saved)
    if not check(message.begins_with("Saved "), message):
        return false
    message = game.load_game(saved)
    return check(message.begins_with("Loaded "), message)


func run() -> void:
    root.size = Vector2i(640, 420)
    var directory := OS.get_environment("OPENCIV3_TEST_SPECIAL_ORDERS")
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    shell.set_preference("game", "prompt_for_research", false)
    var error: String = shell.open_campaign(directory.path_join("unfunded.c7py"))
    if not check(error.is_empty(), error):
        return
    var game: Node = shell.game
    var port := row_id(game, "cities", "Azores")
    var city: Dictionary = JSON.parse_string(game.city_interface(port))
    var port_tile: Dictionary = JSON.parse_string(game.map_context_data(int(city.x), int(city.y)))
    var ship := -1
    for unit in port_tile.units:
        if unit.name == "Caravel":
            ship = int(unit.id)
    if not check(ship >= 0, "The upgrade fixture did not contain a Caravel in Azores"):
        return
    var upgrade := await open_action(shell, ship, "Upgrade")
    if not check(upgrade != null and upgrade.disabled and upgrade.icon != null,
            "An unaffordable upgrade should display its icon and stay disabled: " + game.advisor_interface("special-orders", "") + " unit=" + game.unit_interface() + " quote=" + game.advisor_interface("unit-order", "upgrade -1")):
        return
    shell.native_interface.hide()
    error = shell.open_campaign(directory.path_join("orders.c7py"))
    if not check(error.is_empty(), error):
        return
    var before := unit_at(game, int(city.x), int(city.y), ship)
    var treasury := int(shell.domestic_data().treasury)
    upgrade = await open_action(shell, ship, "Upgrade")
    if not check(upgrade != null and not upgrade.disabled and "Carrack" in upgrade.text,
            "A funded upgrade should name the target and be actionable"):
        return
    var menu: Node = shell.native_interface.get_node("MenuFrame")
    var frame := menu.get_node("Frame") as Control
    if not check(root.get_visible_rect().encloses(frame.get_global_rect())
            and frame.get_global_rect().encloses(upgrade.get_global_rect()),
            "The upgrade button escaped the menu frame"):
        return
    var quote: Dictionary = JSON.parse_string(game.advisor_interface("unit-order", "upgrade -1"))
    var cost := int(str(quote.detail).get_slice(" ", 0))
    upgrade.pressed.emit()
    var after := unit_at(game, int(city.x), int(city.y), ship)
    if not check(cost > 0 and treasury - int(shell.domestic_data().treasury) == cost
            and str(after.get("name", "")) == "Carrack"
            and int(before.max_hp) - int(before.hp) == int(after.max_hp) - int(after.hp),
            "Upgrade did not debit its quoted cost and preserve existing damage"):
        return
    var joiner := row_id(game, "units", "Test Joiner")
    var join := await open_action(shell, joiner, "Join")
    if not check(join != null and "Azores" in join.text, "Joining Azores was not offered"):
        return
    join.pressed.emit()
    var joined: Dictionary = JSON.parse_string(game.city_interface(port))
    if not check(int(joined.population) == int(city.population) + 1 and row_id(game, "units", "Test Joiner") < 0,
            "Joining did not add a citizen and remove the unit"):
        return
    var raider := row_id(game, "units", "Test Raider")
    var pillage := await open_action(shell, raider, "Pillage")
    if not check(pillage != null and "mine" in pillage.text, "Pillaging the mine was not offered"):
        return
    var raid := Vector2i(int(shell.unit_data.x), int(shell.unit_data.y))
    pillage.pressed.emit()
    if not checkpoint(game, "core"):
        return
    var tile: Dictionary = JSON.parse_string(game.map_context_data(raid.x, raid.y))
    var saved_city: Dictionary = JSON.parse_string(game.city_interface(port))
    if not check("Road" in str(tile.notes) and not "Mine" in str(tile.notes)
            and float(unit_at(game, raid.x, raid.y, raider).get("moves", -1.0)) == 0.0
            and int(saved_city.population) == int(joined.population)
            and row_id(game, "units", "Carrack") == ship,
            "Pillage, upgrade, or joining did not survive reloading: " + str(tile)):
        return

    error = shell.open_campaign(directory.path_join("treasure.c7py"))
    if not check(error.is_empty(), error):
        return
    var escort := row_id(game, "units", "Treasure Escort")
    var prize := row_id(game, "units", "Test Treasure")
    var seize := await open_action(shell, escort, "Seize")
    if not check(seize != null and "Test Treasure" in seize.text, "Seizing treasure was not offered"):
        return
    var point := Vector2i(int(shell.unit_data.x), int(shell.unit_data.y))
    treasury = int(shell.domestic_data().treasury)
    seize.pressed.emit()
    var cargo := unit_at(game, point.x, point.y, prize)
    if not check(int(cargo.get("carrier", -1)) == escort, "Seize did not assign the prize to the escort"):
        return
    error = shell.open_campaign(directory.path_join("treasure.c7py"))
    if not check(error.is_empty(), error):
        return
    var before_seizure: Dictionary = JSON.parse_string(game.unit_interface())
    if not check(int(before_seizure.selected) != escort, "The stack action fixture already selected the escort"):
        return
    var changed_prize: String = game.command("mapseize %d %d %d %d %d" %
        [point.x, point.y, escort, -1, int(before_seizure.turn)])
    if not check(changed_prize.begins_with("Native command error: ")
            and unit_at(game, point.x, point.y, prize).get("carrier") == null,
            "The order seized a different prize from the one quoted"):
        return
    game.center_on_tile(point.x, point.y)
    await process_frame
    var map: Node = game.get_node("Map")
    var center: Vector2 = map.tile_screen_position(point.x, point.y)
    var motion := InputEventMouseMotion.new()
    motion.position = center
    motion.global_position = center
    root.push_input(motion, true)
    for pressed in [true, false]:
        var click := InputEventMouseButton.new()
        click.position = center
        click.global_position = center
        click.button_index = MOUSE_BUTTON_RIGHT
        click.pressed = pressed
        root.push_input(click, true)
        await process_frame
    await process_frame
    var stack_menu: PopupMenu = shell.map_context.menu
    var seize_id := -1
    var prize_is_read_only := false
    var escort_shows_stats := false
    var labels: Array[String] = []
    for index in stack_menu.item_count:
        var title := stack_menu.get_item_text(index)
        labels.append(title)
        if title.begins_with("Activate ") and "4/4 Treasure Escort (" in title and title.ends_with(".1/1)"):
            escort_shows_stats = true
        if title == "Test Treasure":
            prize_is_read_only = stack_menu.is_item_disabled(index)
        if title == "Seize Test Treasure with Treasure Escort" and not stack_menu.is_item_disabled(index):
            seize_id = stack_menu.get_item_id(index)
    if not check(stack_menu.visible and seize_id != -1 and prize_is_read_only and escort_shows_stats,
            "The treasure stack menu at %s is visible=%s with entries %s: %s" %
            [center, stack_menu.visible, labels, game.map_context_data(point.x, point.y)]):
        return
    if not check(Rect2i(Vector2i.ZERO, root.size).encloses(Rect2i(stack_menu.position, stack_menu.size)),
            "The treasure stack menu escaped the compact window"):
        return
    var output := OS.get_environment("OPENCIV3_SPECIAL_ORDERS_CAPTURE")
    if not output.is_empty() and DisplayServer.get_name() != "headless":
        await RenderingServer.frame_post_draw
        if not check(root.get_texture().get_image().save_png(output) == OK, "Could not capture the treasure stack menu"):
            return
    stack_menu.hide()
    stack_menu.id_pressed.emit(seize_id)
    await process_frame
    await process_frame
    cargo = unit_at(game, point.x, point.y, prize)
    var seized: Dictionary = JSON.parse_string(game.unit_interface())
    var stack: Dictionary = JSON.parse_string(game.map_context_data(point.x, point.y))
    if not check(int(cargo.get("carrier", -1)) == escort and int(seized.selected) == escort and stack.seizure == null,
            "The stack action did not assign the prize and remove the spent offer"):
        return
    var stale: String = game.command("mapseize %d %d %d %d %d" % [point.x, point.y, escort, prize, int(seized.turn)])
    if not check(stale.begins_with("Native command error: "), "A spent treasure offer was accepted"):
        return
    var capital_id := row_id(game, "cities", "Treasure Capital")
    var capital: Dictionary = JSON.parse_string(game.city_interface(capital_id))
    game.command("select %d" % escort)
    var result: String = game.command("move %d %d" % [int(capital.x), int(capital.y)])
    if not check(checkpoint(game, "treasure")
            and int(shell.domestic_data().treasury) == treasury + 200
            and row_id(game, "units", "Test Treasure") < 0,
            "Delivering treasure to the capital did not award 200 gold and remove the prize: " + result):
        return
    if not await check_ai_delivery(shell, directory.path_join("treasure.c7py"), "Treasure Capital", "Treasure Escort"):
        return
    if not await check_ai_delivery(shell, directory.path_join("fleet.c7py"), "Lisbon", "Test Escort", "Test Caravel"):
        return
    print("SHARED_SPECIAL_ORDERS cost=", cost, " population=", int(joined.population), " treasure=200")
    quit()


func check_ai_delivery(shell: Node, fixture: String, port_name: String, escort_name: String, ship_name := "") -> bool:
    var error: String = shell.open_campaign(fixture)
    if not check(error.is_empty(), error):
        return false
    var game: Node = shell.game
    var ship := row_id(game, "units", ship_name) if not ship_name.is_empty() else -1
    var escort := row_id(game, "units", escort_name)
    var prize := row_id(game, "units", "Test Treasure")
    var city_id := row_id(game, "cities", port_name)
    var capital: Dictionary = JSON.parse_string(game.city_interface(city_id))
    if not check(escort >= 0 and prize >= 0 and (ship_name.is_empty() or ship >= 0), "Missing the treasure convoy"):
        return false
    if ship >= 0:
        var previous: Dictionary = JSON.parse_string(game.unit_interface())
        game.command("select %d" % ship)
        var position: Dictionary = JSON.parse_string(game.unit_interface())
        if not check(int(position.selected) == ship, "Could not select the loaded treasure ship"):
            return false
        var center := root.get_visible_rect().get_center()
        shell.open_map_context(int(position.x), int(position.y), center, false, false)
        var convoy: PopupMenu = shell.map_context.menu
        var ship_row := -1
        var rows: Array[String] = []
        for index in convoy.item_count:
            var title := convoy.get_item_text(index)
            rows.append(title)
            if ship_name + " (" in title:
                ship_row = index
        if not check(convoy.visible and ship_row >= 0 and ship_row + 2 < rows.size()
                and rows[ship_row + 1].begins_with("    ") and escort_name + " (" in rows[ship_row + 1]
                and rows[ship_row + 2] == "        Test Treasure",
                "The convoy stack lost its ship, escort, or nested treasure: %s" % [rows]):
            return false
        convoy.hide()
        if int(previous.selected) >= 0:
            game.command("select %d" % int(previous.selected))
    var result: String = game.command("auto 1")
    var landed := unit_at(game, int(capital.x), int(capital.y), escort)
    var docked := ship < 0 or not unit_at(game, int(capital.x), int(capital.y), ship).is_empty()
    if not check(docked and not landed.is_empty() and landed.carrier == null
            and row_id(game, "units", "Test Treasure") < 0 and "VP 1000" in game.command("victory"),
            "The AI convoy did not arrive and deliver the treasure: " + result):
        return false
    if not checkpoint(game, "fleet" if ship >= 0 else "land"):
        return false
    landed = unit_at(game, int(capital.x), int(capital.y), escort)
    docked = ship < 0 or not unit_at(game, int(capital.x), int(capital.y), ship).is_empty()
    if not check(docked and not landed.is_empty() and landed.carrier == null
            and row_id(game, "units", "Test Treasure") < 0 and "VP 1000" in game.command("victory"),
            "The delivered treasure or convoy positions changed after reloading"):
        return false
    var screenshot := OS.get_environment("OPENCIV3_TEST_FLEET_SCREENSHOT")
    if ship >= 0 and not screenshot.is_empty() and DisplayServer.get_name() != "headless":
        shell.set_unit_animations(false)
        game.center_on_capital()
        await process_frame
        await RenderingServer.frame_post_draw
        return check(root.get_texture().get_image().save_png(screenshot) == OK,
                "Could not capture the fleet after delivery")
    return true
