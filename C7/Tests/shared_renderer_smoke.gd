extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func click_city_tile(interface: Control, center: Vector2i, tile: Vector2i) -> void:
    var mouse := InputEventMouseButton.new()
    mouse.button_index = MOUSE_BUTTON_LEFT
    mouse.pressed = true
    var terrain := interface.find_child("CityTerrain", true, false) as Control
    var map := terrain.get_node("CityMap") as Node2D
    var point := Vector2(512.0, 209.5) + Vector2(tile - center) * Vector2(64.0, 32.0) * 0.85
    var local := map.transform * point
    if DisplayServer.get_name() == "headless":
        mouse.position = local
        terrain.gui_input.emit(mouse)
        return
    mouse.position = terrain.get_global_transform_with_canvas() * local
    mouse.global_position = mouse.position
    root.push_input(mouse, true)
    var release := mouse.duplicate() as InputEventMouseButton
    release.pressed = false
    root.push_input(release, true)


func settle() -> void:
    for frame in range(5):
        await process_frame


func check_minimap(game: Node) -> bool:
    var views := game.find_children("*", "PythonMiniMap", false, false)
    if not check(views.size() == 1, "The campaign needs one shared Rust minimap"):
        return false
    var minimap := views[0] as Control
    var inputs: Dictionary = JSON.parse_string(game.debug_render_inputs()).minimap
    var visibility := PackedInt32Array(inputs.visibility)
    if not check(inputs.frame_loaded, "The minimap is missing its original frame"):
        return false
    if not check(0 in visibility and 1 in visibility and 2 in visibility,
            "The minimap is missing hidden, frontier, or explored tiles"):
        return false
    var map: Node = game.get_node("Map")
    var clicked_tile := Vector2i(52, 52)
    var dragged_tile := Vector2i(55, 53)
    var texture_size := Vector2(int(inputs.width), (int(inputs.height) + 1) >> 1)
    var click := InputEventMouseButton.new()
    click.button_index = MOUSE_BUTTON_LEFT
    click.pressed = true
    for tile in [clicked_tile, dragged_tile]:
        var pixel := Vector2(tile.x + 0.5, (tile.y >> 1) + 0.5)
        var point := minimap.get_global_position() + pixel * minimap.size / texture_size
        if tile == clicked_tile:
            click.position = point
            click.global_position = point
            root.push_input(click, true)
        else:
            var motion := InputEventMouseMotion.new()
            motion.button_mask = MOUSE_BUTTON_MASK_LEFT
            motion.position = point
            motion.global_position = point
            motion.relative = point - click.position
            root.push_input(motion, true)
            var release := click.duplicate() as InputEventMouseButton
            release.pressed = false
            release.position = point
            release.global_position = point
            root.push_input(release, true)
        await settle()
        var center: Vector2 = map.tile_screen_position(tile.x, tile.y)
        var expected := root.get_visible_rect().get_center()
        if not inputs.wrap[1]:
            var zoom: float = map.map_zoom()
            var overflow := (float(inputs.height) + 1.0) * 32.0 * zoom - root.get_visible_rect().size.y
            var top := -70.0 if overflow >= 0.0 else overflow
            var bottom := overflow + 140.0 if overflow >= 0.0 else 0.0
            var y := (float(tile.y) + 1.0) * 32.0 * zoom
            expected.y = y - clampf(y - expected.y, top, bottom)
        if not check(center.distance_to(expected) <= 1.0,
                "The minimap pointed at %s but left that tile at %s instead of %s" % [tile, center, expected]):
            return false
    game.center_on_capital()
    return true


func check_specialist_portraits(interface: Control, game: Node) -> bool:
    var names := ["Entertainer", "Tax Collector", "Scientist", "Entertainer"]
    var yields := ["Luxury +1", "Gold +2", "Science +3", "Luxury +1"]
    var icon_counts := [1, 2, 3, 1]
    for index in names.size():
        await settle()
        var city: Dictionary = JSON.parse_string(game.city_interface(0))
        var portrait := interface.find_child("CityPortrait0", true, false) as TextureButton
        var effects := portrait.get_node_or_null("SpecialistEffects") as Control if portrait != null else null
        if not check(city.residents[0].name == names[index] and city.residents[0].tile == null
                and portrait != null and yields[index] in portrait.tooltip_text
                and effects != null and effects.get_child_count() == icon_counts[index],
                "Missing specialist portrait, effects, or available specialty: " + str(city.residents[0])):
            return false
        if not check(portrait.get_global_rect().grow(0.1).encloses(effects.get_global_rect()),
                "Specialist effects escaped the portrait"):
            return false
        var output := OS.get_environment("OPENCIV3_CITY_CHECK")
        if index == 2 and not output.is_empty() and DisplayServer.get_name() != "headless":
            await RenderingServer.frame_post_draw
            if not check(root.get_texture().get_image().save_png(output.get_basename() + "-specialist.png") == OK,
                    "Could not capture specialist icons"):
                return false
        if index == names.size() - 1:
            continue
        if DisplayServer.get_name() == "headless":
            portrait.pressed.emit()
            continue
        var position := effects.get_global_rect().get_center()
        for pressed in [true, false]:
            var click := InputEventMouseButton.new()
            click.button_index = MOUSE_BUTTON_LEFT
            click.pressed = pressed
            click.position = position
            click.global_position = position
            root.push_input(click, true)
    return true


func check_original_art(atlas: Node, fixture: String) -> bool:
    var clips: Array = JSON.parse_string(FileAccess.get_file_as_string(fixture))
    var decoded := true
    for clip in clips:
        var layers: Dictionary = atlas.load_unit(str(clip.path))
        if layers.is_empty():
            push_error("Could not decode original animation: " + str(clip.path))
            decoded = false
            continue
        for layer in ["base", "clothing"]:
            var image: Image = layers[layer].get_image()
            var hash := HashingContext.new()
            hash.start(HashingContext.HASH_SHA256)
            hash.update(image.get_data())
            if hash.finish().hex_encode() != clip[layer]:
                push_error("Pixel mismatch in original %s layer: %s" % [layer, clip.path])
                decoded = false
    return check(decoded, "Original unit or scenario animation art changed")


func run() -> void:
    root.size = Vector2i(1152, 768)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    shell.set_preference("game", "prompt_for_research", false)
    shell.start_new_campaign("Rome", "Chieftain")
    await settle()
    var game: Node = shell.game
    var status: String = game.campaign_status()
    if not check("Turn 0" in status, status):
        return
    if not check(game.get_node("Map").get_class() == "PythonMapView", "Expected Rust map node"):
        return
    var worker := shell.hud_atlas.load_unit("Carthaginian Worker") as Dictionary
    if not check(not worker.is_empty() and worker.base is Texture2D,
            "The starting worker could not be drawn with available Civilization III media"):
        return
    var original_art := OS.get_environment("OPENCIV3_TEST_FLIC_HASHES")
    if not original_art.is_empty():
        if not check_original_art(shell.hud_atlas, original_art):
            return
        print("SHARED_ORIGINAL_ART PASS")
    if not await check_minimap(game):
        return
    var city: Variant = JSON.parse_string(game.city_interface(0))
    if not check(city is Dictionary and city.name == "Rome", "City snapshot unavailable"):
        return
    var settler: Dictionary = {}
    for choice in city.production_choices:
        if choice.name == "Settler":
            settler = choice
    if not check(settler.get("turns") == "needs population 3", "Settler forecast should show the required population"):
        return
    var frame: Array = game.city_map_data(0)
    if not check(frame.size() == 4 and frame[0].size() > 0 and frame[0].size() % 16 == 0,
            "City map did not supply a display list"):
        return
    var city_atlas := ""
    for path in frame[1]:
        if path.begins_with("Art/Cities/"):
            city_atlas = path
            break
    if not check(not city_atlas.is_empty() and not city_atlas.ends_with("WALL.pcx"),
            "Rome should use the unwalled town atlas before constructing Walls"):
        return
    var original_production: Dictionary = city.production
    shell.choose_city_production(0, int(city.turn), settler)
    await settle()
    var estimate := shell.native_interface.find_child("CityProductionEstimate", true, false) as Label
    if not check(estimate != null and estimate.text == "Needs population 3",
            "The current Settler order did not explain its population requirement"):
        return
    var output := OS.get_environment("OPENCIV3_CITY_CHECK")
    if not output.is_empty() and DisplayServer.get_name() != "headless":
        await RenderingServer.frame_post_draw
        if not check(root.get_texture().get_image().save_png(output.get_basename() + "-population.png") == OK,
                "Could not capture the Settler population requirement"):
            return
    shell.choose_city_production(0, int(city.turn), original_production)
    await settle()
    if not output.is_empty() and DisplayServer.get_name() != "headless":
        await process_frame
        await RenderingServer.frame_post_draw
        var captured := root.get_texture().get_image().save_png(output)
        if not check(captured == OK, "Could not capture the city screen"):
            return
    var interface: Control = shell.native_interface
    var city_map := interface.find_child("CityMap", true, false)
    if not check(city_map != null and not city_map.is_processing_unhandled_input(),
            "The embedded city map should not consume gameplay input"):
        return
    var plots: Variant = JSON.parse_string(frame[3])
    if not check(plots is Array and plots[4].size() > 1 and plots[4][0][4].size() == 6,
            "The renderer did not receive city center yields and workable plots"):
        return
    var center: Vector2i = frame[2]
    var tile := Vector2i(int(city.residents[0].tile[0]), int(city.residents[0].tile[1]))
    var current_assignment := interface.find_child("CityCitizenChoice", true, false) as OptionButton
    if not check(current_assignment.selected >= 0 and current_assignment.text == "tile %d,%d" % [tile.x, tile.y],
            "A citizen's own worked tile is missing from their assignment options"):
        return
    await settle()
    click_city_tile(interface, center, tile)
    city = JSON.parse_string(game.city_interface(0))
    if not check(city.residents[0].tile == null, "Clicking a worked plot did not remove the worker"):
        return
    await settle()
    click_city_tile(interface, center, tile)
    city = JSON.parse_string(game.city_interface(0))
    if not check(city.residents[0].tile == [float(tile.x), float(tile.y)],
            "Clicking an available plot did not assign a worker"):
        return
    var resident := interface.find_child("CityResident", true, false) as OptionButton
    var choices := interface.find_child("CityCitizenChoice", true, false) as OptionButton
    if not check(resident.get_item_text(0).begins_with("1. ") and choices.item_count > 0,
            "The city screen did not show resident names and legal assignments"):
        return
    for index in choices.item_count:
        if choices.get_item_text(index) == "Entertainer":
            choices.select(index)
            choices.item_selected.emit(index)
            break
    if not check(choices.get_item_text(choices.selected) == "Entertainer", "Missing Entertainer option"):
        return
    interface.find_child("CityApplyCitizen", true, false).pressed.emit()
    city = JSON.parse_string(game.city_interface(0))
    if not check(city.residents[0].name == "Entertainer", "The assignment did not change: %s %s" % [shell.city_feedback, str(city.residents[0])]):
        return
    if not await check_specialist_portraits(interface, game):
        return
    click_city_tile(interface, center, center)
    city = JSON.parse_string(game.city_interface(0))
    if not check(city.residents[0].tile is Array, "Clicking the center did not reassign the worker"):
        return
    root.size = Vector2i(640, 420)
    await settle()
    var change := interface.find_child("CityChangeProduction", true, false) as Button
    var scroll := interface.find_child("BodyScroll", true, false) as ScrollContainer
    scroll.ensure_control_visible(change)
    await settle()
    if DisplayServer.get_name() == "headless":
        change.pressed.emit()
    else:
        var point := change.get_global_rect().get_center()
        for pressed in [true, false]:
            var click := InputEventMouseButton.new()
            click.button_index = MOUSE_BUTTON_LEFT
            click.pressed = pressed
            click.position = point
            click.global_position = point
            root.push_input(click, true)
    var popup := interface.get_node("CityProductionPopup") as PopupPanel
    var tree := popup.get_node("ProductionMenu/Choices") as Tree
    await settle()
    var city_frame := interface.find_child("Frame", true, false) as Control
    var bounds := Rect2(Vector2(popup.position), Vector2(popup.size))
    if not check(city_frame.get_global_rect().encloses(bounds) and tree.size.y < popup.size.y
            and absf(bounds.end.y - change.get_global_rect().position.y) <= 8.0,
            "The production picker did not fit above its button inside the compact city frame: picker %s, frame %s, button %s, list %s"
                % [bounds, city_frame.get_global_rect(), change.get_global_rect(), tree.size]):
        return
    if not output.is_empty() and DisplayServer.get_name() != "headless":
        await RenderingServer.frame_post_draw
        if not check(root.get_texture().get_image().save_png(output.get_basename() + "-production.png") == OK,
                "Could not capture the production picker"):
            return
    var choice := tree.get_root().get_first_child()
    while choice != null and choice.get_text(0) != "Barracks":
        choice = choice.get_next()
    if not check(choice != null, "Missing Barracks production choice"):
        return
    choice.select(0)
    tree.item_selected.emit()
    city = JSON.parse_string(game.city_interface(0))
    if not check(city.production.name == "Barracks", "Production did not change to Barracks"):
        return
    interface.find_child("CityHurry", true, false).pressed.emit()
    var dialog := interface.get_node("CityHurryConfirmation") as ConfirmationDialog
    if not check(dialog.visible and "Barracks" in dialog.dialog_text, "Hurry did not open a quote dialog"):
        return
    dialog.canceled.emit()
    var after_cancel: Dictionary = JSON.parse_string(game.city_interface(0))
    if not check(after_cancel.gold == city.gold and after_cancel.production.stored == city.production.stored,
            "Canceling hurry changed city state"):
        return
    interface.close_city()
    if not check(shell.get_node("CanvasLayer/GameHUD").visible, "Closing the city did not restore the HUD"):
        return
    var result: String = game.command("end")
    if not check("Turn 1" in result, result):
        return
    if OS.has_environment("OPENCIV3_REFERENCE_ROOT"):
        var path := "user://shared-renderer-smoke-%d.c7py" % OS.get_process_id()
        result = game.save_game(path)
        if not check(result.begins_with("Saved Python game"), result):
            return
        var file := FileAccess.open(path, FileAccess.READ)
        if not check(file != null and file.get_buffer(2) == PackedByteArray([31, 139]),
                "Expected a gzip-compressed Python save"):
            return
        file.close()
        result = game.command("end")
        if not check("Turn 2" in result, result):
            return
        result = game.load_game(path)
        city = JSON.parse_string(game.city_interface(0))
        DirAccess.remove_absolute(ProjectSettings.globalize_path(path))
        if not check("Turn 1" in result and city is Dictionary and city.production.name == "Barracks", result):
            return
    print("SHARED_RENDERER_SMOKE PASS")
    quit()
