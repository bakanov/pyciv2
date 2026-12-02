extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func click_at(viewport: Viewport, point: Vector2, button: MouseButton) -> void:
    var motion := InputEventMouseMotion.new()
    motion.position = point
    motion.global_position = point
    viewport.push_input(motion, true)
    for pressed in [true, false]:
        var click := InputEventMouseButton.new()
        click.position = point
        click.global_position = point
        click.button_index = button
        click.pressed = pressed
        viewport.push_input(click, true)
        await process_frame

func click_city(city: Window, point: Vector2) -> void:
    await click_at(root, Vector2(city.position) + city.get_final_transform() * point, MOUSE_BUTTON_LEFT)

func menu_entry(menu: PopupMenu, prefix: String) -> int:
    for index in range(menu.item_count):
        if menu.get_item_text(index).begins_with(prefix):
            return index
    return -1

func choose_entry(menu: PopupMenu, index: int) -> void:
    menu.set_item_accelerator(index, KEY_F8)
    var confirm := InputEventKey.new()
    confirm.keycode = KEY_F8
    confirm.pressed = true
    assert(menu.activate_item_by_event(confirm))
    await process_frame

func run_test() -> void:
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
    var probe := Node.new()
    probe.set_script(load("res://Tests/HumanUnitSmoke.py"))
    root.add_child(probe)
    var location: Vector2 = probe.call("human_city")
    var hurry_cost: int = probe.call("prepare_hurry")
    var game: Node = load("res://PythonGame.tscn").instantiate()
    root.add_child(game)
    current_scene = game
    for frame in range(20):
        await process_frame
        if game.call("awaiting_human"):
            break
    var dialog := game.get_node("City") as Window
    var map := game.get_node("Map")
    map.call("center_tile", int(location.x), int(location.y))
    await process_frame
    var position: Vector2 = map.call("tile_screen_position", int(location.x), int(location.y))
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = position
        event.global_position = position
        event.button_index = MOUSE_BUTTON_LEFT
        event.double_click = pressed
        event.pressed = pressed
        root.push_input(event, true)
        await process_frame
    if not dialog.visible or dialog.title != "Roma":
        push_error("HUMAN_CITY_SMOKE: Double-click at %s in %s did not open Roma. Status: %s" % [
            position, root.size, game.get_node("HUD/Units/UnitStatus").text])
        quit(1)
        return
    assert(Rect2i(Vector2i.ZERO, root.size).encloses(Rect2i(dialog.position, dialog.size)))
    var food := dialog.get_node("Contents/FoodBox") as Control
    assert("12 of 20 food" in food.tooltip_text and "Granary holds 10" in food.tooltip_text)
    assert(food.get_node("GranaryLabel").is_visible_in_tree())
    var improvements := dialog.get_node("Contents/Improvements") as ItemList
    var garrison := dialog.get_node("Contents/Garrison") as ItemList
    assert(improvements.item_count >= 5 and improvements.get_item_text(0) == "Palace")
    assert(improvements.get_item_icon(0) != null and garrison.item_count > 0 and garrison.get_item_icon(0) != null)
    var hurry := game.get_node("Hurry") as ConfirmationDialog
    dialog.get_node("Contents/Hurry").emit_signal("pressed")
    var hurry_message := hurry.get_node("Contents/Message") as Label
    var hurry_portrait := hurry.get_node("Contents/Portrait") as TextureRect
    if not hurry.visible or not "Hurry Worker in Roma?" in hurry_message.text \
            or not str(hurry_cost) in hurry_message.text or hurry_portrait.texture == null:
        push_error("HUMAN_CITY_SMOKE: Hurry quote did not open")
        quit(1)
        return
    hurry.get_cancel_button().pressed.emit()
    await process_frame
    if not dialog.visible or hurry.visible or probe.call("check_hurry"):
        push_error("HUMAN_CITY_SMOKE: Canceling a hurry quote changed production or visibility (%s, %s, %s)" % [
            dialog.visible, hurry.visible, probe.call("check_hurry")])
        quit(1)
        return
    game.call("close_city")
    var context := game.get_node("MapContext") as PopupMenu
    await click_at(root, position, MOUSE_BUTTON_RIGHT)
    assert(context.visible and menu_entry(context, "Hurry Production") >= 0)
    await choose_entry(context, menu_entry(context, "Hurry Production"))
    if not hurry.visible or dialog.visible or not "Roma" in hurry.dialog_text:
        push_error("HUMAN_CITY_SMOKE: Hurry did not open over the map (%s, %s, %s, %s)" % [
            hurry.visible, dialog.visible, hurry.get_parent().name, hurry.dialog_text])
        quit(1)
        return
    await click_city(hurry, hurry.get_ok_button().get_global_rect().get_center())
    if dialog.visible or hurry.visible or not probe.call("check_hurry"):
        push_error("HUMAN_CITY_SMOKE: Confirming hurry did not apply the quote (city open %s, prompt open %s, quote applied %s)" % [
            dialog.visible, hurry.visible, probe.call("check_hurry")])
        quit(1)
        return
    game.call("open_city", int(location.x), int(location.y))
    var shields := dialog.get_node("Contents/ShieldBox") as Control
    var shield_amount: PackedStringArray = dialog.get_node("Contents/ShieldBoxLabel").text.trim_prefix("Shields ").split("/")
    assert(shield_amount.size() == 2 and int(shield_amount[0]) > 0 and shield_amount[0] == shield_amount[1])
    assert("%s of %s shields" % [shield_amount[0], shield_amount[1]] in shields.tooltip_text)
    var terrain := dialog.get_node("Contents/Terrain") as SubViewportContainer
    var city_map := terrain.get_node("Viewport/Map")
    await RenderingServer.frame_post_draw
    assert(city_map.call("draw_count") > 0)
    var worked: Vector2 = probe.call("worked_tile")
    var tile_point: Vector2 = terrain.position + city_map.call("tile_screen_position", int(worked.x), int(worked.y))
    await click_city(dialog, tile_point)
    assert(not probe.call("city_works_tile", int(worked.x), int(worked.y)))
    await click_city(dialog, tile_point)
    assert(probe.call("city_works_tile", int(worked.x), int(worked.y)))
    var center: Vector2 = terrain.position + city_map.call("tile_screen_position", int(location.x), int(location.y))
    await click_city(dialog, center)
    var assignments := dialog.get_node("Contents/Assignment") as OptionButton
    assignments.select(0)
    dialog.get_node("Contents/Assign").emit_signal("pressed")
    await process_frame
    if not probe.call("city_has_specialist"):
        push_error("HUMAN_CITY_SMOKE: Citizen assignment did not apply")
        quit(1)
        return
    var portraits := dialog.get_node("Contents/CitizenPortraits")
    var specialist := portraits.get_node("Citizen0") as TextureButton
    assert(specialist.texture_normal != null and "Entertainer" in specialist.tooltip_text)
    assert(specialist.get_child_count() > 0 and specialist.get_child(0).texture != null)
    var content := portraits.get_child(specialist.get_index() - 1) as TextureButton
    var happy := portraits.get_child(specialist.get_index() - 2) as TextureButton
    var mood_order := content.tooltip_text.begins_with("Content ") and happy.tooltip_text.begins_with("Happy ")
    var mood_gap := is_equal_approx(content.position.x - happy.position.x, 2 * happy.size.x)
    var specialist_gap := is_equal_approx(specialist.position.x - content.position.x, 2 * content.size.x)
    if not (mood_order and mood_gap and specialist_gap):
        push_error("HUMAN_CITY_SMOKE: Citizen groups had the wrong order or spacing")
        quit(1)
        return
    specialist.pressed.emit()
    await process_frame
    specialist = portraits.get_node("Citizen0")
    assert("Tax Collector" in specialist.tooltip_text)
    assert(specialist.get_child_count() > 0 and specialist.get_child(0).texture != null)
    var resource_icons := dialog.get_node("Contents/Strategic/Scroll/Icons")
    assert(resource_icons.get_child_count() > 0 and resource_icons.get_child(0).get_child(0).texture != null)
    var change := dialog.get_node("Contents/Production") as TextureButton
    assert(change.texture_normal != null and change.get_node("Icon").texture != null)
    await click_city(dialog, change.get_global_rect().get_center())
    var picker := dialog.get_node("Contents/ProductionPicker") as TextureRect
    var choices := picker.get_node("Choices") as Tree
    if not picker.visible or choices.get_root() == null:
        push_error("HUMAN_CITY_SMOKE: Production button did not open the picker. Button %s, hovered %s, window %s, status %s" % [
            change.get_global_rect(), dialog.gui_get_hovered_control(), dialog.size, dialog.get_node("Contents/Error").text])
        quit(1)
        return
    var first := choices.get_root().get_first_child()
    var wealth: TreeItem
    var entry := first
    while entry != null:
        if entry.get_text(0) == "Wealth":
            assert(wealth == null, "Wealth appeared twice")
            wealth = entry
        entry = entry.get_next()
    if not picker.visible or picker.texture == null or wealth == null or first == wealth:
        push_error("HUMAN_CITY_SMOKE: Production choices missing")
        quit(1)
        return
    assert(first.get_icon(0) != null and not first.get_text(1).is_empty())
    assert(wealth.get_icon(0) != null and wealth.get_text(1) == "Ongoing")
    choices.scroll_to_item(wealth, true)
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().get_region(Rect2i(dialog.position, dialog.size)).save_png(
        "res://../.tools/python-city-production.png")
    var row := choices.get_item_area_rect(wealth, 0)
    await click_city(dialog, choices.get_global_rect().position + row.get_center())
    if not dialog.visible or not picker.visible or not probe.call("city_makes_wealth"):
        push_error("HUMAN_CITY_SMOKE: Choosing Wealth did not update production while keeping the city open")
        quit(1)
        return
    assert(change.get_node("Name").text == "Wealth" and not change.get_node("Clothing").visible)
    if not "Wealth" in game.get_node("Map").call("city_label_text", 0):
        push_error("HUMAN_CITY_SMOKE: City label did not refresh")
        quit(1)
        return
    var escape := InputEventKey.new()
    escape.keycode = KEY_ESCAPE
    escape.pressed = true
    root.push_input(escape, true)
    await process_frame
    assert(dialog.visible and not picker.visible)
    for key in [KEY_RIGHT, KEY_LEFT]:
        var navigation := InputEventKey.new()
        navigation.keycode = key
        navigation.pressed = true
        root.push_input(navigation, true)
        await process_frame
        assert(("Roma" == dialog.title) == (key == KEY_LEFT))
    var close := dialog.get_node("Contents/Close") as TextureButton
    assert(close.texture_normal != null)
    await click_city(dialog, close.get_global_rect().get_center())
    assert(not dialog.visible)
    var production := game.get_node("MapProduction") as PopupMenu
    var motion := InputEventMouseMotion.new()
    motion.position = position
    motion.global_position = position
    root.push_input(motion, true)
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = position
        event.global_position = position
        event.button_index = MOUSE_BUTTON_RIGHT
        event.shift_pressed = true
        event.pressed = pressed
        root.push_input(event, true)
        await process_frame
    if not production.visible or production.item_count < 2 or production.get_item_icon(0) == null:
        push_error("HUMAN_CITY_SMOKE: Shift-right-click did not show production choices with original icons. Visible: %s, items: %s, status: %s" % [
            production.visible, production.item_count, game.get_node("HUD/Units/UnitStatus").text])
        quit(1)
        return
    production.hide()
    production.id_pressed.emit(production.get_item_id(0))
    if dialog.visible or probe.call("city_makes_wealth") or "Wealth" in game.get_node("Map").call("city_label_text", 0):
        push_error("HUMAN_CITY_SMOKE: Map production selection did not update Roma")
        quit(1)
        return
    map.call("pan", root.size.x * 0.38, 0)
    var edge_position: Vector2 = map.call("tile_screen_position", int(location.x), int(location.y))
    await click_at(root, edge_position, MOUSE_BUTTON_RIGHT)
    var activate_at_edge := menu_entry(context, "Activate ")
    assert(context.visible and menu_entry(context, "Terrain Info") >= 0 and activate_at_edge >= 0)
    await choose_entry(context, activate_at_edge)
    var activated: int = game.call("selected_unit")
    assert(activated >= 0 and position.is_equal_approx(map.call("tile_screen_position", int(location.x), int(location.y))))
    await click_at(root, position, MOUSE_BUTTON_RIGHT)
    var fortify := menu_entry(context, "Fortify All")
    assert(fortify >= 0)
    await choose_entry(context, fortify)
    assert(not context.visible and probe.call("city_stack_fortified") >= 2)
    assert(game.call("selected_unit") >= 0 and game.call("selected_unit") != activated)
    map.call("center_tile", int(location.x), int(location.y))
    await process_frame
    await click_at(root, position, MOUSE_BUTTON_RIGHT)
    var wake := menu_entry(context, "Wake All")
    assert(context.visible and wake >= 0)
    await choose_entry(context, wake)
    assert(not context.visible and probe.call("city_stack_fortified") == 0)
    await click_at(root, position, MOUSE_BUTTON_RIGHT)
    assert(context.visible and menu_entry(context, "Change Production") >= 0)
    await choose_entry(context, menu_entry(context, "Change Production"))
    assert(production.visible and not context.visible)
    production.hide()
    await process_frame
    await click_at(root, position, MOUSE_BUTTON_RIGHT)
    assert(context.visible and menu_entry(context, "Abandon City") >= 0)
    await choose_entry(context, menu_entry(context, "Abandon City"))
    var abandon := game.get_node("Abandon") as ConfirmationDialog
    if not abandon.visible or dialog.visible or not "Roma" in abandon.dialog_text:
        push_error("HUMAN_CITY_SMOKE: Abandon confirmation did not open")
        quit(1)
        return
    await click_city(abandon, abandon.get_ok_button().get_global_rect().get_center())
    if dialog.visible or not probe.call("city_abandoned"):
        push_error("HUMAN_CITY_SMOKE: Abandon did not remove city and leave ruins")
        quit(1)
        return
    var padua_residents := dialog.get_node("Contents/Residents") as OptionButton
    game.call("open_city", 47, 55)
    assert(dialog.visible and dialog.title == "Padua")
    assert(not padua_residents.get_item_text(2).ends_with("(unhappy)"))
    game.call("close_city")
    assert(game.call("open_tile_context", 47, 55, Vector2(100, 100)))
    var activate := menu_entry(context, "Activate ")
    assert(activate >= 0)
    assert("Padua Garrison" in context.get_item_text(activate))
    await choose_entry(context, activate)
    game.call("step_unit", 0, -2)
    game.call("open_city", 47, 55)
    assert(padua_residents.get_item_text(2).ends_with("(unhappy)"),
        "Padua did not refresh its citizen moods after its garrison left")
    game.call("close_city")
    print("HUMAN_CITY_SMOKE: PASS — production, map hurry and abandon, city navigation, storage, citizen assignments, mood refresh and stack orders")
    quit(0)
