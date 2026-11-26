extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func run_test() -> void:
    assert(not ClassDB.class_exists("CSharpScript"))
    change_scene_to_file("res://UIElements/MainMenu/main_menu.tscn")
    await process_frame
    await process_frame
    current_scene.get_node("%MainMenuContainer/Credits").emit_signal("pressed")
    await process_frame
    await process_frame
    assert(current_scene.scene_file_path == "res://UIElements/Credits/Credits.tscn")
    var panel := current_scene.get_node("CreditsScrollContainer") as ScrollContainer
    var label := panel.get_node("CreditsContainer/CreditsLabel") as RichTextLabel
    assert(label.text.contains("OpenCiv3 contributors"))
    assert(label.text.contains("[b]Notices for OpenCiv3[/b]"))
    assert(label.text.contains("[url=https://www.openciv3.org]www.openciv3.org[/url]"))
    assert(current_scene.get_node("Background").texture != null)
    var before := panel.scroll_vertical
    await create_timer(1.0).timeout
    assert(panel.scroll_vertical > before, "Credits did not scroll")
    panel.scroll_vertical = 0
    await create_timer(0.3).timeout
    assert(panel.scroll_vertical == 0, "Manual scrolling should pause automatic scrolling")
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-credits.png")
    current_scene.get_node("ExitButton").emit_signal("pressed")
    await process_frame
    await process_frame
    assert(current_scene.scene_file_path == "res://UIElements/MainMenu/main_menu.tscn")
    print("CREDITS_SMOKE: PASS — menu, content, textures, scrolling, manual pause and return")
    current_scene.queue_free()
    await process_frame
    quit(0)
