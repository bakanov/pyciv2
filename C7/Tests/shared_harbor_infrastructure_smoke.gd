extends "res://Tests/shared_harbor_standing_smoke.gd"


func run() -> void:
    root.size = Vector2i(1050, 720)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    shell = current_scene
    ui = shell.native_interface
    var started: String = shell.open_campaign(OS.get_environment("OPENCIV3_TEST_INFRASTRUCTURE_SAVE"))
    if not check(started.is_empty(), started): return
    await frames()
    shell.game.command("select " + OS.get_environment("OPENCIV3_TEST_PAVING_WORKER"))
    shell.refresh_unit_hud()
    shell.game.center_on_tile(20, 12)
    await frames(6)

    await tap(shell.unit_buttons.work)
    var paving: Button
    for option: Button in ui.find_children("WorkerJob_*", "Button", true, false):
        if "Cobblestone Road" in option.text:
            paving = option
            break
    if not check(is_instance_valid(paving) and paving.icon != null, "The worker menu needs a Cobblestone Road order and icon"): return
    await snap("OPENCIV3_TEST_PAVING_ORDER_PNG")
    await tap(paving)
    shell.game.command("select " + OS.get_environment("OPENCIV3_TEST_PAVING_WORKER"))
    shell.refresh_unit_hud()
    var worker: Dictionary = JSON.parse_string(shell.game.unit_interface())
    if not check("Cobblestone Road" in str(worker.get("worker_job", "")), "The worker did not begin paving: " + shell.status.text): return

    shell.open_domestic_city(0)
    await frames()
    var production: TextureButton
    for choice: TextureButton in ui.find_children("*", "TextureButton", true, false):
        if choice.tooltip_text == "Change production":
            production = choice
            break
    if not check(is_instance_valid(production), "The city has no production picker"): return
    # Open the same production picker as the city button. Its rows select and
    # confirm in one gesture.
    production.pressed.emit()
    await frames()
    var tree := ui.find_child("Choices", true, false) as Tree
    if not check(is_instance_valid(tree), "Missing city production choices"): return
    var row := tree.get_root().get_first_child()
    while row != null and row.get_text(0) != "Trade Harbor":
        row = row.get_next()
    if not check(row != null, "Monarchy did not unlock the Trade Harbor in Ostia"): return
    row.select(0)
    tree.item_selected.emit()
    await frames(4)
    var city: Dictionary = JSON.parse_string(shell.game.city_interface(0))
    if not check(city.production.name == "Trade Harbor", "Trade Harbor was not queued"): return
    ui.close_city()

    var laid := false
    for _i in range(10):
        await end_human_turn()
        var tile: Dictionary = JSON.parse_string(shell.game.map_context_data(16, 12))
        if "Cobblestone Road" in " ".join(tile.get("notes", [])):
            laid = true
            break
    if not check(laid, "Cobblestone Road did not reach the map on completion"): return
    city = JSON.parse_string(shell.game.city_interface(0))
    var names: Array = city.buildings.map(func(building): return building.name)
    if not check("Trade Harbor" in names and not "Harbor" in names, "The Trade Harbor did not replace the ordinary Harbor"): return
    shell.game.center_on_tile(21, 12)
    await frames(8)
    await snap("OPENCIV3_TEST_COBBLESTONE_MAP_PNG")
    shell.open_domestic_city(0)
    await frames(5)
    var inventory := ui.find_child("CityInventory", true, false) as ItemList
    if not check(inventory != null, "Missing city inventory"): return
    var completed_row := -1
    for i in inventory.item_count:
        if inventory.get_item_text(i) == "Trade Harbor":
            completed_row = i
            break
    if not check(completed_row >= 0, "The completed Trade Harbor is missing from the city screen"): return
    inventory.select(completed_row)
    inventory.ensure_current_is_visible()
    await snap("OPENCIV3_TEST_TRADE_HARBOR_PNG")
    print("TRADE INFRASTRUCTURE OK · native worker order, paved map tile, city production and Harbor replacement")
    quit()
