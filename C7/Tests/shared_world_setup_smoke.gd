extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func click_caption(panel: Node, caption: String) -> void:
    for button in panel.find_children("*", "Button", true, false):
        if button.text == caption:
            button.pressed.emit()
            return


func wait_until_generation_finishes(shell: Node, setup: Node) -> int:
    var deadline := Time.get_ticks_msec() + 30000
    var ticks := 0
    while shell.native_menu != null and setup.is_processing() and Time.get_ticks_msec() < deadline:
        await create_timer(0.02).timeout
        ticks += 1
    return ticks


func dismiss_dawn(shell: Node) -> bool:
    var interface: Control = shell.native_interface
    var greeting := interface.find_child("DawnGreeting", true, false) as Label
    var begin := interface.find_child("BeginCivilization", true, false) as Button
    var data: Dictionary = JSON.parse_string(shell.game.advisor_interface("dawn", ""))
    if not check(interface.visible and interface.popup_art != null and greeting != null and begin != null
            and greeting.text == "%s · %s leads %s" % [data.date, data.leader, data.civilization],
            "New campaign did not show Dawn of Civilization with the campaign greeting and classic artwork"):
        return false
    var technologies := interface.find_child("DawnTechnologies", true, false) as Label
    if not check(data.technologies.is_empty() or (technologies != null
            and technologies.text == "Starting technologies · " + ", ".join(data.technologies)),
            "Dawn of Civilization did not show the starting technologies"):
        return false
    var before: String = shell.game.campaign_status()
    shell.end_turn()
    if not check(shell.game.campaign_status() == before, "End Turn ran under Dawn of Civilization"):
        return false
    begin.pressed.emit()
    return check(not interface.visible, "Begin did not dismiss Dawn of Civilization")


func run() -> void:
    root.size = Vector2i(1152, 768)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    var menu: Node = shell.native_menu
    menu.get_node("%MainMenuContainer/NewGame").pressed.emit()
    var setup := menu.get_node_or_null("WorldSetup")
    if not check(setup != null, "New Game did not open world setup"):
        return
    for name in ["LandformPreview", "ClimatePreview", "TemperaturePreview", "AgePreview"]:
        var preview := setup.find_child(name, true, false) as TextureRect
        if not check(preview != null and preview.texture != null, "Original preview artwork missing: " + name):
            return
    var seed := setup.find_child("MapSeed", true, false) as LineEdit
    seed.text = "invalid"
    click_caption(setup, "Next")
    if not check(not setup.find_child("SetupError", true, false).text.is_empty(), "Invalid seed was accepted"):
        return
    seed.text = "42"
    var size := setup.find_child("WorldSize", true, false) as OptionButton
    var pacing := setup.find_child("Pacing", true, false) as OptionButton
    if not check(pacing != null and pacing.text == "Classic Civ III" and pacing.item_count == 2,
            "The world setup did not default to Classic Civ III pacing"):
        return
    var automatic: Dictionary = setup.autopilot_plan()
    var auto_size: Array = setup.options[2][int(automatic.size_id)]
    if int(auto_size[1]) == 80 and int(auto_size[2]) == 80:
        var civilizations := mini(6, mini(int(auto_size[3]), setup.options[0].size()))
        if not check(automatic.classic_pacing and automatic.opponents.size() + 1 == civilizations,
                "Autopilot did not use Classic pacing and the small-map civilization count"):
            return
    var size_index := OS.get_environment("OPENCIV3_TEST_WORLD_SIZE").to_int()
    size.select(clampi(size_index, 0, size.item_count - 1))
    setup.find_child("OceanCoverage", true, false).select(0)
    click_caption(setup, "Next")
    if not check(setup.find_child("Civilization", true, false).item_count > 4,
            "The player screen did not read the installation's civilizations"):
        return
    click_caption(setup, "No Opponents")
    setup.world["ocean"] = 65
    click_caption(setup, "Start Game")
    await wait_until_generation_finishes(shell, setup)
    var submit := setup.find_child("StartWorld", true, false) as Button
    if not check(not submit.disabled and "Invalid ocean coverage" in setup.find_child("SetupError", true, false).text,
            "A failed generation did not return control to the setup screen"):
        return
    setup.world["ocean"] = 60
    var generation_start := Time.get_ticks_msec()
    click_caption(setup, "Start Game")
    if not check(submit.disabled and setup.is_processing() and shell.native_menu == menu,
            "World setup did not return to the menu event loop during generation"):
        return
    if not check("already being generated" in shell.game.begin_world_generation("{}"),
            "A second generation job was accepted"):
        return
    shell.open_load_dialog()
    if not check(not shell.load_dialog.visible, "Load Game opened over the world generation screen"):
        return
    var ticks := await wait_until_generation_finishes(shell, setup)
    if not check(shell.native_menu == null,
            "Could not start custom game: " + (setup.find_child("SetupError", true, false).text if is_instance_valid(setup) else "")):
        return
    print("World generation completed in %d ms across %d UI polls" % [Time.get_ticks_msec() - generation_start, ticks])
    var capture := OS.get_environment("OPENCIV3_DAWN_CAPTURE")
    if not capture.is_empty():
        await RenderingServer.frame_post_draw
        if not check(root.get_texture().get_image().save_png(capture) == OK, "Could not capture Dawn of Civilization"):
            return
    if not dismiss_dawn(shell):
        return
    var snapshot: String = shell.game.campaign_status()
    var units: String = shell.game.command("units")
    var map: String = shell.game.command("map")
    if not check(snapshot.begins_with("4000 BC") and "Turn 0" in snapshot and "0 cities" in snapshot
            and int(JSON.parse_string(shell.game.unit_interface()).get("selected", -1)) >= 0,
            "Custom world did not begin with playable starting units: " + snapshot):
        return
    var before: Dictionary = JSON.parse_string(shell.game.unit_interface())
    var settler := Vector2i(-1, -1)
    for line in units.split("\n"):
        if "HP" not in line:
            continue
        var unit_id := int(line.strip_edges().trim_prefix("*").strip_edges().get_slice(" ", 0))
        shell.game.command("select %d" % unit_id)
        var unit: Dictionary = JSON.parse_string(shell.game.unit_interface())
        if unit.get("can_found", false):
            settler = Vector2i(int(unit.x), int(unit.y))
            break
    shell.game.command("select %d" % int(before.selected))
    if not check(settler.x >= 0, "The newly generated world has no unit that can found a city"):
        return
    var map_view: Node = shell.game.get_node("Map")
    var center: Vector2 = map_view.tile_screen_position(settler.x, settler.y)
    if not check(center.distance_to(root.get_visible_rect().get_center()) <= 1.0,
            "The new map did not open over the starting settler"):
        return
    map_view.pan_by(Vector2(50, -30))
    var panned: Vector2 = map_view.tile_screen_position(settler.x, settler.y)
    var key := InputEventKey.new()
    key.physical_keycode = KEY_H
    key.pressed = true
    root.push_input(key)
    if not check(map_view.tile_screen_position(settler.x, settler.y).is_equal_approx(panned),
            "H moved the camera before a capital had been founded"):
        return
    var path: String = shell.campaign_save_path()
    var result: String = shell.game.save_game(path)
    if not check(result.begins_with("Saved "), result):
        return
    result = shell.open_campaign(path)
    if not check(result.is_empty() and not shell.native_interface.visible and shell.game.campaign_status() == snapshot
            and shell.game.command("units") == units and shell.game.command("map") == map,
            "The custom world did not survive reloading: " + result):
        return
    DirAccess.remove_absolute(ProjectSettings.globalize_path(path))
    var world_report: String = shell.game.map_options_report()
    var size_before := world_report.get_slice("\n", 0)
    var civilization: Dictionary = JSON.parse_string(shell.game.advisor_interface("dawn", ""))
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    shell = current_scene
    menu = shell.native_menu
    menu.get_node("%MainMenuContainer/QuickStart").pressed.emit()
    setup = menu.get_node_or_null("WorldSetup")
    if not check(setup != null and setup.is_processing(), "Quick Start did not start background world generation"):
        return
    var plan: Dictionary = setup.pending_plan.duplicate()
    if not check(plan.size_id == size_index and plan.ocean == 60 and plan.classic_pacing
            and plan.civilization == civilization.civilization
            and not plan.opponents.is_empty() and plan.opponents.all(func(opponent): return opponent == "NONE"),
            "Quick Start did not reuse the saved world and player settings"):
        return
    await wait_until_generation_finishes(shell, setup)
    if not check(shell.native_menu == null, "Quick Start did not finish generating a campaign"):
        return
    var quick_report: String = shell.game.map_options_report()
    if not check("0 cities" in shell.game.campaign_status() and quick_report.get_slice("\n", 0) == size_before
            and "World seed: %d\n" % int(plan.seed) in quick_report,
            "Quick Start did not open the newly generated world"):
        return
    if not dismiss_dawn(shell):
        return
    print("SHARED_WORLD_SETUP PASS")
    shell.quit_game()
