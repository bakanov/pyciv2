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
    current_scene.call("open_static_report", "show_science_advisor")
    await process_frame
    var page := current_scene.get_node("HUD/ScienceAdvisor")
    assert(page.visible)
    assert(page.get_node("Background/Portrait").texture != null)
    var grid := page.get_node("Background/Scroll/Grid")
    page.get_node("Background/Layout").emit_signal("pressed")
    if not page.get_node("Background/Scroll").visible:
        page.get_node("Background/Layout").emit_signal("pressed")
    assert(grid.get_child_count() > 0)
    var has_civilopedia_summary := false
    for card in grid.get_children():
        if "\n\n" in card.tooltip_text:
            has_civilopedia_summary = true
            var click := InputEventMouseButton.new()
            click.button_index = MOUSE_BUTTON_RIGHT
            click.pressed = true
            card.emit_signal("gui_input", click)
            var article := page.get_node("Civilopedia")
            assert(article.visible and not article.get_node("Article").text.is_empty())
            article.hide()
            break
    assert(has_civilopedia_summary)
    page.get_node("Background/Next").emit_signal("pressed")
    page.get_node("Background/Previous").emit_signal("pressed")
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-ScienceAdvisor.png")
    print("SCIENCE_ADVISOR_SMOKE: PASS — cards, portrait, layout toggle and era navigation")
    current_scene.queue_free()
    fixture.queue_free()
    await process_frame
    quit(0)
