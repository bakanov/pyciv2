extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func select_option(dialog: Window, button: Button) -> void:
    var center := Vector2(dialog.position) + button.get_global_rect().get_center()
    var motion := InputEventMouseMotion.new()
    motion.position = center
    root.push_input(motion, true)
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = center
        event.global_position = center
        event.button_index = MOUSE_BUTTON_LEFT
        event.pressed = pressed
        root.push_input(event, true)
        await process_frame

func run_test() -> void:
    assert(not ClassDB.class_exists("CSharpScript"))
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
    change_scene_to_file("res://PythonGame.tscn")
    await process_frame
    await process_frame
    for frame in range(30):
        await process_frame
        if current_scene.call("awaiting_human"):
            break
    assert(current_scene.call("awaiting_human"))
    var reports := {"show_wonders_view": "WondersView", "show_space_race_view": "SpaceRaceView", "show_demographics_view": "DemographicsView"}
    for action in reports:
        var shortcut := InputEventAction.new()
        shortcut.action = action
        shortcut.pressed = true
        Input.parse_input_event(shortcut)
        await process_frame
        var report := current_scene.get_node("HUD/" + reports[action])
        assert(report.visible)
        assert(report.get_node("Background").texture != null)
        assert(not report.get_node("Background/Details/Columns/Body").text.is_empty())
        if reports[action] == "DemographicsView":
            assert("Treasury" in report.get_node("Background/Details/Columns/Secondary").text)
        await RenderingServer.frame_post_draw
        root.get_texture().get_image().save_png("res://../.tools/python-" + reports[action] + ".png")
        report.get_node("Background/ExitButton").emit_signal("pressed")
        assert(not report.visible)
    current_scene.call("open_static_report", "show_wonders_view")
    current_scene.call("open_static_report", "show_demographics_view")
    assert(not current_scene.get_node("HUD/WondersView").visible)
    current_scene.call("open_victory_report")
    assert(not current_scene.get_node("HUD/DemographicsView").visible)
    assert(current_scene.get_node("HUD/VictoryReport").visible)
    fixture.call("complete_spaceship")
    current_scene.call("open_static_report", "show_space_race_view")
    var space_report := current_scene.get_node("HUD/SpaceRaceView")
    var launch := space_report.get_node("Background/Launch") as Button
    assert(not launch.disabled)
    launch.emit_signal("pressed")
    assert(not space_report.visible)
    var notice := current_scene.get_node("VictoryNotice") as AcceptDialog
    var message := notice.get_node("Contents/Message") as Label
    assert(notice.visible and notice.title == "Victory" and "won by space race" in message.text)
    assert(notice.get_node("Contents/Background").texture != null)
    await process_frame
    await select_option(notice, notice.get_node("Contents/Continue"))
    assert(not notice.visible and current_scene.call("awaiting_human"))
    fixture.call("prepare_time_limit")
    current_scene.get_node("HUD/Bar/EndTurn").emit_signal("pressed")
    var riot := current_scene.get_node("CityRiotWarning") as ConfirmationDialog
    if riot.visible:
        riot.get_ok_button().emit_signal("pressed")
    for frame in range(120):
        if notice.visible:
            break
        await process_frame
    assert(notice.visible and "won by time limit" in message.text)
    await process_frame
    assert(not current_scene.call("awaiting_human"))
    await select_option(notice, notice.get_node("Contents/Retire"))
    for frame in range(30):
        await process_frame
        if current_scene != null and current_scene.name == "MainMenu":
            break
    assert(current_scene != null and current_scene.name == "MainMenu")
    print("STATIC_REPORTS_SMOKE: PASS — reports, continuing after spaceship victory, and retiring after the time limit")
    fixture.queue_free()
    await process_frame
    quit(0)
