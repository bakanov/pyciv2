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
    current_scene.get_node("HUD/Bar/Victory").emit_signal("pressed")
    await process_frame
    var report := current_scene.get_node("HUD/VictoryReport")
    assert(report.visible)
    assert(report.get_node("VictoryStatusBG").texture != null)
    assert(report.get_node("VictoryStatusBG/GridHeader").get_child_count() == 3)
    var grid := report.get_node("VictoryStatusBG/Grid")
    assert(grid.get_child_count() >= 30)
    var count := grid.get_child_count()
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-victory-report.png")
    report.get_node("VictoryStatusBG/Close").emit_signal("pressed")
    assert(not report.visible)
    var shortcut := InputEventAction.new()
    shortcut.action = "show_victory_status_view"
    shortcut.pressed = true
    Input.parse_input_event(shortcut)
    await process_frame
    assert(report.visible and grid.get_child_count() == count)
    print("VICTORY_REPORT_SMOKE: PASS — gameplay button, populated report, close and refresh")
    current_scene.queue_free()
    fixture.queue_free()
    await process_frame
    quit(0)
