extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func run_test() -> void:
    assert(not ClassDB.class_exists("CSharpScript"))
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
    var generated := Node.new()
    generated.set_script(load("res://Tests/GeneratedTerrainSmoke.py"))
    root.add_child(generated)
    assert(generated.call("prepare"))
    var view: Node2D = load("res://Map/python_map_view.tscn").instantiate()
    root.add_child(view)
    view.call("zoom_at", 0.35, 0.0, 0.0)
    view.call("center_tile", 40, 30)
    await process_frame
    await process_frame
    await RenderingServer.frame_post_draw
    if view.call("draw_count") <= 0 or view.call("feature_count") <= 0:
        push_error("GENERATED_TERRAIN_SMOKE: missing terrain or features")
        quit(1)
        return
    var capture := root.get_texture().get_image()
    assert(capture.save_png("res://../.tools/python-generated-terrain.png") == OK)
    print("GENERATED_TERRAIN_SMOKE: PASS — generated terrain rendered using the production map view")
    view.queue_free()
    generated.queue_free()
    fixture.queue_free()
    await process_frame
    quit(0)
