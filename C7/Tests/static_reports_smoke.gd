extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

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
    var notice := current_scene.get_node("Notice") as AcceptDialog
    assert(notice.visible and "wins by space race" in notice.dialog_text)
    print("STATIC_REPORTS_SMOKE: PASS — report shortcuts, switching, and spaceship launch")
    current_scene.queue_free()
    fixture.queue_free()
    await process_frame
    quit(0)
