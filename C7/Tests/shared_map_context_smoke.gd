extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func right_click(point: Vector2, shift := false, alt := false) -> void:
    if DisplayServer.get_name() != "headless":
        # Embedded popups hand focus back asynchronously when they close.
        for frame in range(12):
            if root.has_focus():
                break
            await process_frame
        await create_timer(0.08).timeout
    var motion := InputEventMouseMotion.new()
    motion.position = point
    motion.global_position = point
    root.push_input(motion, true)
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = point
        event.global_position = point
        event.button_index = MOUSE_BUTTON_RIGHT
        event.shift_pressed = shift
        event.alt_pressed = alt
        event.pressed = pressed
        root.push_input(event, true)
        await process_frame
    await process_frame


func open_tile_menu(map: Node, point: Vector2) -> void:
    if map.route_active():
        await right_click(point)
    await right_click(point)


func use_entry(menu: PopupMenu, label: String) -> bool:
    for index in menu.item_count:
        if menu.get_item_text(index).begins_with(label) and not menu.is_item_disabled(index):
            var id := menu.get_item_id(index)
            menu.hide()
            menu.id_pressed.emit(id)
            await process_frame
            await process_frame
            return true
    return false


func hold_shift(pressed: bool) -> void:
    var event := InputEventKey.new()
    event.keycode = KEY_SHIFT
    event.pressed = pressed
    Input.parse_input_event(event)
    Input.flush_buffered_events()


func capture(name: String) -> void:
    var directory := OS.get_environment("OPENCIV3_MAP_CONTEXT_CHECK")
    if directory.is_empty() or DisplayServer.get_name() == "headless":
        return
    RenderingServer.force_draw()
    root.get_texture().get_image().save_png(directory.path_join(name + ".png"))


func run() -> void:
    if DisplayServer.get_name() == "headless":
        root.size = Vector2i(1152, 768)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    shell.start_new_campaign("Rome", "Chieftain")
    await create_timer(0.15).timeout
    var game: Node = shell.game
    var city: Dictionary = JSON.parse_string(game.city_interface(0))
    var map: Node = game.get_node("Map")
    var interaction: Node = shell.map_context
    var menu: PopupMenu = interaction.menu
    var center: Vector2 = map.tile_screen_position(int(city.x), int(city.y))

    await open_tile_menu(map, center)
    if not check(menu.visible and not shell.native_interface.visible, "Right-click at %s did not open the map menu. Terrain panel visible: %s. Tile: %s" % [
            center, interaction.terrain_info.visible, game.map_context_data(int(city.x), int(city.y))]):
        return
    var labels: Array[String] = []
    for index in menu.item_count:
        labels.append(menu.get_item_text(index))
    if not check(labels.has("Activate Worker (0.0.1/1)"), "The Worker row lost its movement and unit stats: %s" % [labels]):
        return
    await capture("map-context")
    var anchor := menu.position
    hold_shift(true)
    var activated := await use_entry(menu, "Activate Worker")
    hold_shift(false)
    if not check(activated, "Owned Worker was absent from the stack menu"):
        return
    if not check(menu.visible and menu.position == anchor,
            "Shift+Activate did not reopen the stack menu at the same position"):
        return
    var active_unit: Dictionary = JSON.parse_string(game.unit_interface())
    if not check(active_unit.name == "Worker", "Selecting a stack item did not activate its unit"):
        return
    if not check(await use_entry(menu, "Activate Worker") and not menu.visible,
            "Activating a unit without Shift kept the stack menu open"):
        return

    var orders := "%d %d" % [int(city.x), int(city.y)]
    var stack: Dictionary = JSON.parse_string(game.map_context_data(int(city.x), int(city.y)))
    if not check(not shell.unit_buttons.fortify.disabled, "The selected Worker cannot use Fortify"):
        return
    shell.unit_buttons.fortify.pressed.emit()
    stack = JSON.parse_string(game.map_context_data(int(city.x), int(city.y)))
    if not check(stack.units.any(func(unit): return unit.name == active_unit.name and unit.fortified),
            "Fortify did not persist the selected Worker's stance"):
        return
    game.command("mapstack %s wake %d" % [orders, int(city.turn)])
    stack = JSON.parse_string(game.map_context_data(int(city.x), int(city.y)))
    if not check(int(stack.fortify) > 0, "The starting stack has no unit that can fortify"):
        return
    var fortified: String = game.command("mapstack %s fortify %d" % [orders, int(city.turn)])
    stack = JSON.parse_string(game.map_context_data(int(city.x), int(city.y)))
    if not check(fortified.begins_with("Fortified") and int(stack.wake) > 0, "The stack did not fortify"):
        return
    var woke: String = game.command("mapstack %s wake %d" % [orders, int(city.turn)])
    stack = JSON.parse_string(game.map_context_data(int(city.x), int(city.y)))
    if not check(woke.begins_with("Woke") and int(stack.wake) == 0, "The stack did not wake"):
        return

    await capture("terrain-before")
    await open_tile_menu(map, center)
    if not check(await use_entry(menu, "Terrain Info"), "Terrain Info was absent"):
        return
    var info: Control = interaction.terrain_info
    if not check(info.visible and not info.get_node("Box/Yields").text.is_empty()
            and info.get_node("Box/Background").texture != null, "Terrain report or original artwork was absent"):
        return
    var before: String = game.command("units")
    var direction := InputEventKey.new()
    direction.physical_keycode = KEY_KP_4
    direction.pressed = true
    root.push_input(direction)
    if not check(info.visible and game.command("units") == before and not map.movement_playing(),
            "A movement key acted behind the terrain inspector"):
        return
    await capture("terrain-info")
    var initial_size := root.size
    root.size = Vector2i(640, 420)
    await process_frame
    await process_frame
    if not check(info.visible and root.get_visible_rect().encloses(info.get_node("Box").get_global_rect()),
            "Resizing left the terrain inspector outside the window"):
        return
    root.size = initial_size
    await process_frame
    await process_frame
    info.get_node("Box/Close").pressed.emit()
    await process_frame
    await process_frame
    await capture("terrain-restored")

    await right_click(center, true)
    var picker := interaction.get_node_or_null("MapProduction") as PopupPanel
    if not check(picker != null and picker.visible and not shell.native_interface.visible,
            "Shift-right-click did not open the production picker over the map"):
        return
    await capture("map-production")
    var tree := picker.get_node("ProductionMenu/Choices") as Tree
    var row := tree.get_root().get_first_child()
    while row != null and row.get_text(0) != "Barracks":
        row = row.get_next()
    if not check(row != null, "The production picker did not list Barracks"):
        return
    row.select(0)
    tree.item_selected.emit()
    await process_frame
    city = JSON.parse_string(game.city_interface(0))
    if not check(city.production.name == "Barracks" and not shell.native_interface.visible,
            "Selecting production did not update the city on the map"):
        return

    await open_tile_menu(map, center)
    if not check(await use_entry(menu, "Hurry Production"), "The map menu lacked Hurry Production"):
        return
    var hurry := shell.get_node_or_null("CityHurryConfirmation") as ConfirmationDialog
    if not check(hurry != null and hurry.visible and "Barracks" in hurry.dialog_text, "Hurry did not open for Barracks"):
        return
    hurry.canceled.emit()
    await process_frame

    await open_tile_menu(map, center)
    if not check(await use_entry(menu, "Abandon City"), "The map menu lacked Abandon City"):
        return
    var abandon := shell.get_node_or_null("CityAbandonConfirmation") as ConfirmationDialog
    if not check(abandon != null and abandon.visible and "Rome" in abandon.dialog_text,
            "Abandon did not quote the selected city"):
        return
    abandon.canceled.emit()
    await process_frame
    if not check(not game.city_interface(0).is_empty() and not shell.native_interface.visible,
            "Canceling abandonment changed the city or opened the city screen"):
        return

    await right_click(center, false, true)
    if not check(info.visible and not menu.visible, "Alt-right-click did not go directly to terrain inspection"):
        return
    info.hide()
    var world: Array = JSON.parse_string(game.debug_render_inputs()).map.world
    if world[2]:
        game.center_on_tile(int(city.x) + int(world[0]), int(city.y))
        var wrapped_center := root.get_visible_rect().get_center()
        await right_click(wrapped_center, false, true)
        var focus: Variant = JSON.parse_string(game.debug_render_inputs()).map.terrain_inspection
        if not check(info.visible and interaction.inspected_tile == Vector2i(int(city.x), int(city.y))
                and focus is Array
                and Vector2(focus[1][0], focus[1][1]).is_equal_approx(wrapped_center),
                "Terrain Info did not stay over the clicked copy of the wrapped tile"):
            return
        await capture("terrain-wrapped")
        info.hide()
    shell.open_map_context(-9999, -9999, center, false, true)
    if not check(info.visible and info.get_node("Box/Unknown").visible and not info.get_node("Box/Yields").visible,
            "Inspection disclosed details for unexplored terrain"):
        return
    if OS.has_environment("OPENCIV3_EXPECT_SHUTDOWN_WAV"):
        shell.preview_audio("Sfx", "extra.warrior.victory")
        if not check(shell.preview_player.playing and shell.preview_player.stream is AudioStreamWAV,
                "The WAV test sample did not start"):
            return
    if not check(not auto_accept_quit, "Closing the main window bypasses the audio cleanup"):
        return
    root.close_requested.emit()
    if not check(not shell.preview_player.playing and shell.preview_player.stream == null,
            "The main window close left the preview stream active"):
        return
    print("SHARED_MAP_CONTEXT PASS")
