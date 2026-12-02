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
    var background := report.get_node("VictoryStatusBG") as TextureRect
    assert(background.texture != null and report.size == root.get_visible_rect().size)
    assert(background.position.is_equal_approx((report.size - background.size) / 2))
    assert(report.get_node("VictoryStatusBG/GridHeader").get_child_count() == 3)
    var standings := report.get_node("VictoryStatusBG/Standings") as ScrollContainer
    var grid := standings.get_node("Grid")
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
    report.get_node("VictoryStatusBG/Close").emit_signal("pressed")
    var score: int = fixture.call("defeat_player_for_report")
    var notice := current_scene.get_node("MilitaryNotice") as AcceptDialog
    for frame in range(30):
        await process_frame
        if notice.visible:
            break
    assert(notice.visible and score > 0)
    notice.get_node("Contents/Acknowledge").emit_signal("pressed")
    await process_frame
    root.push_input(shortcut)
    await process_frame
    assert(report.visible and grid.get_child_count() > count)
    var labels: Array[String] = []
    for child in grid.get_children():
        labels.append(child.text)
    for label in ["Result", "Defeated", "City Elimination", "Victory Points", str(score)]:
        assert(label in labels)
    standings.size.y = 200
    await process_frame
    standings.get_v_scroll_bar().value = standings.get_v_scroll_bar().max_value
    await process_frame
    assert(standings.scroll_vertical > 0)
    assert(not current_scene.call("has_failed"))

    current_scene.call("back_to_menu")
    await scene_changed
    fixture.call("stage_pacific_allied_victory")
    change_scene_to_file("res://PythonGame.tscn")
    await scene_changed
    for frame in range(30):
        if current_scene.call("awaiting_human"):
            break
        await process_frame
    assert(current_scene.call("awaiting_human"))
    current_scene.call("finish_turn")
    var victory := current_scene.get_node("VictoryNotice") as AcceptDialog
    for frame in range(120):
        if victory.visible:
            break
        await process_frame
    assert(victory.visible and fixture.call("allied_victory_recorded"))
    assert("Allies won by victory points" in victory.get_node("Contents/Message").text)
    if victory.title != "Victory":
        push_error("VICTORY_REPORT_SMOKE: coalition win was displayed as " + victory.title)
        quit(1)
        return
    print("VICTORY_REPORT_SMOKE: PASS — F8 after defeat, recorded score, scrollable standings and shared Allied victory")
    current_scene.queue_free()
    fixture.queue_free()
    await process_frame
    quit(0)
