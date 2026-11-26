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
    current_scene.call("open_static_report", "show_domestic_advisor")
    await process_frame
    var page := current_scene.get_node("HUD/DomesticAdvisor")
    assert(page.visible)
    assert(page.get_node("Background/ScrollContainer/VBoxContainer").get_child_count() > 0)
    assert(page.get_node("Background/Portrait").texture != null)
    var slider := page.get_node("Background/ScienceSlider")
    slider.value = 3
    assert(page.get_node("Background/ScienceRate").text == "30%")
    page.get_node("Background/MoreScience").emit_signal("pressed")
    assert(slider.value == 4)
    page.get_node("Background/LessScience").emit_signal("pressed")
    assert(slider.value == 3)
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-DomesticAdvisor.png")
    page.get_node("Background/Close").emit_signal("pressed")
    assert(not page.visible)
    current_scene.call("open_static_report", "show_domestic_advisor")
    assert(page.visible)
    print("DOMESTIC_ADVISOR_SMOKE: PASS — rows, portrait, spending slider/buttons, close and reopen")
    current_scene.queue_free()
    fixture.queue_free()
    await process_frame
    quit(0)
