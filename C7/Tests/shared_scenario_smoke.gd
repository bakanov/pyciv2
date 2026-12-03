extends SceneTree

var output := OS.get_environment("OPENCIV3_SCENARIO_CHECK")

func _initialize() -> void:
    run.call_deferred()

func capture(label: String) -> void:
    await process_frame
    if output.is_empty() or DisplayServer.get_name() == "headless":
        return
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png(output.path_join(label + ".png"))

func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition

func resident_moods(city: Dictionary) -> Array[int]:
    var moods: Array[int] = []
    for resident in city.residents:
        moods.append(int(resident.mood))
    return moods


func check_scenario_checkpoint(shell: Node, scenario: String) -> bool:
    var game: Node = shell.game
    var options: Variant = JSON.parse_string(game.reference_biq_options(scenario))
    if not check(options is Dictionary and "Spain" in options.get("civilizations", [])
            and "Sid" in options.get("difficulties", []), "The save fixture needs Spain and Sid difficulty"):
        return false
    var error: String = shell.finish_scenario_start(game.start_reference_biq("Spain", "Sid"))
    if not check(error.is_empty(), error):
        return false
    if not check("1490 AD" in shell.unit_panel.get_node("Status").text,
            "The HUD still described the previous campaign on entry"):
        return false
    if not check("Madrid" in game.command("cities") and "Difficulty: Sid" in game.map_options_report(),
            "The campaign did not start as Spain on Sid"):
        return false
    game.command("research automatic")
    var spending: String = game.command("economy 4 2").get_slice("\n", 0)
    if not check(spending.begins_with("Science 4/10, luxury 2/10"), spending):
        return false
    var status: String = game.campaign_status()
    var cities: String = game.command("cities")
    var extension := ".c7py" if OS.has_environment("OPENCIV3_REFERENCE_ROOT") else ".c7native"
    var path := "user://discovery-checkpoint-%d%s" % [OS.get_process_id(), extension]
    var saved: String = game.save_game(path)
    if not check(saved.begins_with("Saved "), saved):
        return false
    shell.refresh_unit_hud()
    await capture("discovery-before-save-reload")
    game.command("economy 0 0")
    error = shell.open_campaign(path)
    DirAccess.remove_absolute(ProjectSettings.globalize_path(path))
    if not check(error.is_empty(), "Could not reload Spain on Sid: " + error):
        return false
    await capture("discovery-after-save-reload")
    if not check(game.command("cities") == cities and "Difficulty: Sid" in game.map_options_report(),
            "The save changed the campaign civilization or difficulty"):
        return false
    var restored: String = game.command("economy").get_slice("\n", 0)
    return check(restored == spending and game.campaign_status() == status,
            "The save changed the campaign status or spending: %s vs %s" % [restored, spending])


func check_barricade_art(shell: Node, scenario: String) -> bool:
    var game: Node = shell.game
    var options: Variant = JSON.parse_string(game.reference_biq_options(scenario))
    if not check(options is Dictionary and "Japan" in options.get("civilizations", []),
            "The terrain-art fixture needs WWII in the Pacific"):
        return false
    var error: String = shell.finish_scenario_start(game.start_reference_biq("Japan", "Monarch"))
    if not check(error.is_empty(), error):
        return false
    shell.set_observer_mode(true)
    game.center_on_tile(19, 33)
    var input: Dictionary = JSON.parse_string(game.debug_render_inputs()).map
    var preferred: String = game.resolve_campaign_asset("Art/Terrain/TerrainBuildings.pcx")
    var preferred_width := pcx_width(preferred)
    var barricades := 0
    for offset in range(0, input.commands.size(), 16):
        if int(input.commands[offset]) != 0:
            continue
        var source := str(input.strings[int(input.commands[offset + 9])])
        if not source.to_lower().ends_with("/terrainbuildings.pcx"):
            continue
        var x := int(input.commands[offset + 3])
        var right := x + int(input.commands[offset + 5])
        if not check(right <= pcx_width(source), "Terrain improvement crop exceeded its source atlas: " + source):
            return false
        if right <= preferred_width and not check(source == preferred, "The preferred terrain atlas was bypassed"):
            return false
        if x == 384 and int(input.commands[offset + 4]) == 0:
            barricades += 1
    if not check(barricades > 0, "The WWII map did not issue a barricade draw command"):
        return false
    await capture("wwii-barricades")
    return true


func pcx_width(path: String) -> int:
    var file := FileAccess.open(path, FileAccess.READ)
    if file == null or file.get_length() < 128:
        return 0
    file.seek(4)
    var left := file.get_16()
    file.seek(8)
    return file.get_16() - left + 1


func double_click_tile(game: Node, tile: Vector2i) -> void:
    var point: Vector2 = game.get_node("Map").tile_screen_position(tile.x, tile.y)
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = point
        event.global_position = point
        event.button_index = MOUSE_BUTTON_LEFT
        event.double_click = pressed
        event.pressed = pressed
        root.push_input(event, true)
        await process_frame
    await process_frame


func choose_map_action(shell: Node, tile: Vector2i, action: String) -> bool:
    var map: Node = shell.game.get_node("Map")
    var point: Vector2 = map.tile_screen_position(tile.x, tile.y)
    shell.open_map_context(tile.x, tile.y, point, false, false)
    var menu: PopupMenu = shell.map_context.menu
    if not menu.visible:
        return false
    for index in menu.item_count:
        if menu.get_item_text(index).begins_with(action):
            var id := menu.get_item_id(index)
            menu.hide()
            menu.id_pressed.emit(id)
            await process_frame
            await process_frame
            return true
    return false


func check_locked_diplomacy(shell: Node) -> bool:
    shell.show_diplomacy("Carthage")
    for _frame in range(4):
        await process_frame
    var panel: Control = shell.native_interface
    var status := panel.find_child("DiplomacyStatus", true, false) as Label
    var leader := panel.find_child("DiplomacyLeader", true, false) as Label
    var portrait := panel.find_child("DiplomacyPortrait", true, false) as TextureRect
    var path: String = shell.game.resolve_campaign_asset("Art/Advisors/x_Hannibal advisor.pcx")
    var expected: Texture2D = shell.hud_atlas.load_classic(path, Rect2(0, 115, 115, 115), false, false)
    if not check(path.contains("/Rise of Rome/") and portrait != null and expected != null
            and portrait.texture == expected and leader != null and leader.text == "Hannibal",
            "Diplomacy did not use Hannibal's scenario-specific portrait"):
        return false
    if not check(status != null and "locks these civilizations at war" in status.text,
            "Diplomacy hid the scenario's locked-war rule"):
        return false
    var audience: Button
    for button in panel.find_children("*", "Button", true, false):
        if button.text in ["Sign Peace", "Declare War", "Right of Passage"] and not check(button.disabled,
                "A locked enemy offered " + button.text):
            return false
        if button.text == "Request an Audience":
            audience = button
    if not check(audience != null and not audience.disabled, "Diplomacy did not offer to request an audience"):
        return false
    await capture("scenario-diplomacy")
    audience.pressed.emit()
    var body := panel.find_child("Body", true, false)
    for label in body.find_children("*", "Label", true, false):
        if "refuses to negotiate" in label.text:
            panel.hide()
            return true
    return check(false, "A locked enemy did not refuse the requested audience")


func run() -> void:
    root.size = Vector2i(1152, 768)
    var scenario := OS.get_environment("OPENCIV3_TEST_BIQ")
    if not check(FileAccess.file_exists(scenario), "Set OPENCIV3_TEST_BIQ to 2 MP Rise of Rome.biq"):
        return
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    var menu: Node = shell.native_menu
    menu.get_node("%MainMenuContainer/LoadScenario").pressed.emit()
    var picker: FileDialog = menu.scenario_dialog
    if not check(picker.visible, "File picker not visible"):
        return
    root.size = Vector2i(640, 420)
    picker.file_selected.emit(scenario)
    for _frame in range(5):
        await process_frame
    var setup := menu.get_node_or_null("ScenarioSetup") as Control
    if not check(setup != null, "Scenario options are missing from the shared setup screen"):
        return
    var setup_frame := setup.find_child("Frame", true, false) as Control
    var player := setup.find_child("Civilization", true, false) as OptionButton
    var difficulty := setup.find_child("Difficulty", true, false) as OptionButton
    var portrait := setup.find_child("ScenarioPortrait", true, false) as TextureRect
    var leader := setup.find_child("ScenarioLeader", true, false) as Label
    var cancel := setup.find_child("CancelScenario", true, false) as Button
    var start := setup.find_child("StartScenario", true, false) as Button
    if not check(root.get_visible_rect().encloses(setup_frame.get_global_rect())
            and setup_frame.get_global_rect().encloses(start.get_global_rect())
            and setup_frame.get_global_rect().encloses(cancel.get_global_rect())
            and setup_frame.get_global_rect().encloses(difficulty.get_global_rect()),
            "The setup screen or its controls escaped the frame at compact width"):
        return
    if not check(player.item_count > 1 and not leader.text.is_empty() and portrait.texture != null,
            "The scenario did not display the initial civilization's leader and portrait"):
        return
    var leader_text := leader.text
    var leader_art := portrait.texture
    var different := (player.selected + 1) % player.item_count
    player.select(different)
    player.item_selected.emit(different)
    if not check(leader.text != leader_text and portrait.texture != null and portrait.texture != leader_art,
            "Choosing another civilization did not update its leader and portrait"):
        return
    var load_shortcut := InputEventKey.new()
    load_shortcut.keycode = KEY_L
    load_shortcut.ctrl_pressed = true
    load_shortcut.pressed = true
    root.push_input(load_shortcut)
    if not check(not shell.load_dialog.visible, "The campaign load shortcut ran behind scenario setup"):
        return
    await capture("scenario-confirmation")
    var escape := InputEventKey.new()
    escape.keycode = KEY_ESCAPE
    escape.pressed = true
    root.push_input(escape)
    await process_frame
    if not check("Choose a scenario first" in shell.game.start_reference_biq("Rome", "Monarch")
            and shell.native_menu == menu and not menu.has_node("ScenarioSetup"),
            "Escape did not discard the prepared scenario and return to the menu"):
        return
    root.size = Vector2i(1152, 768)
    menu.get_node("%MainMenuContainer/LoadScenario").pressed.emit()
    picker.file_selected.emit(scenario)
    await process_frame
    difficulty = menu.find_child("Difficulty", true, false) as OptionButton
    if not check(difficulty != null, "Scenario options missing after reopening the picker"):
        return
    for i in difficulty.item_count:
        if difficulty.get_item_text(i) == "Monarch":
            difficulty.select(i)
    start = menu.find_child("StartScenario", true, false) as Button
    start.pressed.emit()
    await process_frame
    var game: Node = shell.game
    var status: String = game.command("status")
    if not check("350 BC" in status and "77 cities" in status, status):
        return
    var capital: Vector2 = game.get_node("Map").tile_screen_position(47, 67)
    if not check(capital.distance_to(root.get_visible_rect().get_center()) <= 1.0,
            "The Rise of Rome scenario did not open over its capital"):
        return
    var map: Node = game.get_node("Map")
    var world: Array = JSON.parse_string(game.debug_render_inputs()).map.world
    map.pan_by(Vector2(100000.0, 0.0))
    var west: float = JSON.parse_string(game.debug_render_inputs()).map.camera[0]
    map.pan_by(Vector2(-100000.0, 0.0))
    var east: float = JSON.parse_string(game.debug_render_inputs()).map.camera[0]
    var east_limit: float = (float(world[0]) + 1.0) * 64.0 * map.map_zoom() - root.get_visible_rect().size.x
    if not check(not world[2] and is_zero_approx(west) and is_equal_approx(east, east_limit),
            "The camera panned past an unwrapped side of the scenario map"):
        return
    game.center_on_capital()
    await create_timer(0.15).timeout
    var advisor := shell.native_interface.find_child("MenuTitle", true, false) as Label
    if advisor != null and advisor.text == "Science Advisor":
        shell.native_interface.hide()
    var panel: Control = shell.unit_panel
    if not check(panel.get_node("Frame").texture != null and panel.get_node("Unit/Picture").texture != null,
            "The shared HUD did not render the status frame and selected unit"):
        return
    if not check("Legionary" in panel.get_node("Unit/Text").text and "350 BC" in panel.get_node("Status").text,
            "The status panel did not show the scenario unit and campaign"):
        return
    if not check(shell.unit_buttons.wait.icon != null and shell.unit_buttons.fortify.icon != null,
            "Unit action artwork is missing"):
        return
    shell.set_map_grid(true)
    await process_frame
    if not check(game.get_node("Map").grid_tiles_drawn() > 0, "Scenario terrain did not receive grid lines"):
        return
    shell.set_map_grid(false)
    await process_frame
    await capture("shared-map")
    if not await check_locked_diplomacy(shell):
        return
    await double_click_tile(game, Vector2i(47, 67))
    var data: Variant = JSON.parse_string(game.city_interface(shell.selected_city))
    if not check(shell.native_interface.visible and data is Dictionary and data.name == "Roma",
            "Double-clicking Roma did not open its city screen"):
        return
    var production_art: String = data.production.art
    if not check(production_art.is_absolute_path() and production_art.get_extension().to_lower() == "flc"
            and not shell.hud_atlas.load_unit(production_art).is_empty(),
            "The active production preview did not use the campaign animation: %s" % production_art):
        return
    var moods := resident_moods(data)
    if not check(moods == [0, 1, 1, 1, 2, 2], "Roma's starting citizen moods were not applied: %s" % [moods]):
        return
    await capture("shared-city")
    var frame: Array = game.city_map_data(shell.selected_city)
    if not check(frame.size() == 4, "No Rust draw commands for the city"):
        return
    var atlas: Node = shell.hud_atlas
    var clips := []
    for path in frame[1]:
        if path.to_lower().ends_with(".flc"):
            clips.append(path.get_file())
            if not check(not atlas.load_unit(path).is_empty(), "Rust could not decode " + path):
                return
    if not check(not clips.is_empty(), "No original scenario unit clips in the display list"):
        return
    print("ORIGINAL SCENARIO CLIPS ", clips)
    shell.native_interface.close_city()
    await double_click_tile(game, Vector2i(48, 68))
    if not check(not shell.native_interface.visible, "Double-clicking beside Roma opened its city screen"):
        return
    var stack: Dictionary = JSON.parse_string(game.map_context_data(47, 67))
    var initial := int(stack.fortify)
    if not check(initial > 1 and await choose_map_action(shell, Vector2i(47, 67), "Fortify All"), "Roma's stack menu lacked Fortify All"):
        return
    stack = JSON.parse_string(game.map_context_data(47, 67))
    if not check(int(stack.fortify) == 0 and int(stack.wake) == initial, "Fortify All did not fortify Roma's stack"):
        return
    if not check(await choose_map_action(shell, Vector2i(47, 67), "Wake All"), "Roma's stack menu lacked Wake All"):
        return
    stack = JSON.parse_string(game.map_context_data(47, 67))
    if not check(int(stack.wake) == 0 and int(stack.fortify) == initial, "Wake All did not wake Roma's stack"):
        return
    print("ROMA STACK PASS")
    game.center_on_tile(53, 91)
    await process_frame
    var foreign: Dictionary = JSON.parse_string(game.map_context_data(53, 91))
    if not check(foreign.foreign_city.name == "Syracuse" and foreign.foreign_units.size() == 1
            and foreign.contacts[0].name == "Carthage", "Syracuse did not show its top defender and owner"):
        return
    await double_click_tile(game, Vector2i(53, 91))
    if not check(not shell.native_interface.visible and shell.selected_city == int(data.id),
            "Double-clicking Syracuse opened another civilization's city screen"):
        return
    if not check(await choose_map_action(shell, Vector2i(53, 91), "Contact Carthage"),
            "Contact Carthage was missing from the map menu"):
        return
    var notice: AcceptDialog
    for child in shell.map_context.get_children():
        if child is AcceptDialog and child.title == "Foreign Advisor":
            notice = child
    if not check(notice != null and notice.visible and "Carthage refused" in notice.dialog_text,
            "The locked enemy did not refuse contact"):
        return
    await capture("foreign-audience-refused")
    notice.confirmed.emit()
    await process_frame
    print("SYRACUSE CONTACT PASS")
    var extension := ".c7py" if OS.has_environment("OPENCIV3_REFERENCE_ROOT") else ".c7native"
    var path := "user://scenario-check-%d%s" % [OS.get_process_id(), extension]
    if not check(game.save_game(path).begins_with("Saved "), "Scenario save failed"):
        return
    if not check("Turn 1" in game.command("end"), game.native_status()):
        return
    if not check("Turn 0" in game.load_game(path), game.native_status()):
        return
    var city_id := int(data.id)
    if not check("Hurried production for 1 population" in game.command("hurry %d" % city_id),
            "Could not hurry production with forced labor"):
        return
    data = JSON.parse_string(game.city_interface(city_id))
    if not check(resident_moods(data) == [1, 1, 1, 1, 2] and data.production.stored == data.production.cost,
            "Forced labor did not update Roma's citizens and shields: %s" % [resident_moods(data)]):
        return
    shell.open_domestic_city(city_id)
    await capture("forced-labor-city")
    shell.native_interface.close_city()
    if not check("Turn 0" in game.load_game(path), game.native_status()):
        return
    DirAccess.remove_absolute(ProjectSettings.globalize_path(path))
    if not check("luxury 10/10" in game.command("economy 0 10"), "Could not raise luxury spending"):
        return
    data = JSON.parse_string(game.city_interface(city_id))
    if not check(resident_moods(data) == [0, 0, 0, 0, 0, 0], "Roma's portraits did not reflect luxury spending"):
        return
    if not check("luxury 0/10" in game.command("economy 5 0"), "Could not restore luxury spending"):
        return
    data = JSON.parse_string(game.city_interface(city_id))
    if not check(resident_moods(data) == moods, "Roma's portraits did not return to their starting moods"):
        return
    if not check(game.command("citizen %d 2 0" % city_id).begins_with("Assigned"), "Could not appoint an Entertainer"):
        return
    data = JSON.parse_string(game.city_interface(city_id))
    if not check(data.residents[2].name == "Entertainer" and resident_moods(data) == [0, 0, 1, 1, 1, 2],
            "The Entertainer did not update Roma's citizen moods: %s" % [resident_moods(data)]):
        return
    shell.open_domestic_city(city_id)
    await capture("entertainer-city")
    var portraits: Array[String] = []
    for head in shell.native_interface.find_children("CityPortrait*", "TextureButton", true, false):
        portraits.append(str(head.name))
    if not check(portraits == ["CityPortrait0", "CityPortrait1", "CityPortrait3",
            "CityPortrait4", "CityPortrait5", "CityPortrait2"],
            "The Entertainer interrupted the mood groups: %s" % [portraits]):
        return
    var worker := shell.native_interface.find_child("CityPortrait5", true, false) as TextureButton
    worker.pressed.emit()
    var residents := shell.native_interface.find_child("CityResident", true, false) as OptionButton
    if not check(residents.get_selected_id() == 5,
            "Selecting a reordered portrait did not select the same resident"):
        return
    var discovery := OS.get_environment("OPENCIV3_TEST_DISCOVERY_BIQ")
    if not discovery.is_empty():
        shell.native_interface.close_city()
        if not await check_scenario_checkpoint(shell, discovery):
            return
        print("SHARED_SCENARIO_CHECKPOINT PASS")
    var wwii := OS.get_environment("OPENCIV3_TEST_WWII_BIQ")
    if not wwii.is_empty():
        shell.native_interface.close_city()
        if not await check_barricade_art(shell, wwii):
            return
        print("SHARED_BARRICADE_ART PASS")
    print("SHARED_SCENARIO PASS")
    quit()
