extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func run_test() -> void:
    assert(not ClassDB.class_exists("CSharpScript"))
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
    var view: Node2D = load("res://Map/python_map_view.tscn").instantiate()
    root.add_child(view)
    await process_frame
    await process_frame
    if view.call("draw_count") <= 0:
        push_error("MAP_SMOKE: No terrain drawn")
        quit(1)
        return
    if view.call("unit_count") <= 0:
        push_error("MAP_SMOKE: No units drawn in the Rome viewport")
        quit(1)
        return
    if view.call("river_count") <= 0:
        push_error("MAP_SMOKE: No rivers drawn in the Rome viewport")
        quit(1)
        return
    if view.call("resource_count") <= 0:
        push_error("MAP_SMOKE: No resource icons drawn in the Rome viewport")
        quit(1)
        return
    if view.call("feature_count") <= 0:
        push_error("MAP_SMOKE: No terrain features drawn in the Rome viewport")
        quit(1)
        return
    if view.call("improvement_count") <= 0:
        push_error("MAP_SMOKE: No improvements drawn in the Rome viewport")
        quit(1)
        return
    if view.call("city_label_text", 0) != "Roma : 7\nWorker : 1":
        push_error("MAP_SMOKE: Roma label does not match initialized economy")
        quit(1)
        return
    if view.call("city_count") <= 0 or not fixture.call("city_atlas_valid"):
        push_error("MAP_SMOKE: City sprites are missing")
        quit(1)
        return
    if view.call("border_count") <= 0 or not fixture.call("borders_tinted"):
        push_error("MAP_SMOKE: Borders missing or not recolored")
        quit(1)
        return
    var options_before: String = view.call("map_options")
    view.call("toggle_animations")
    var options_after: String = view.call("map_options")
    if options_before == options_after or not "Unit animations:" in options_after:
        push_error("MAP_SMOKE: Unit animation toggle did not update map options")
        quit(1)
        return
    view.call("toggle_animations")
    if "--capture" in OS.get_cmdline_user_args():
        await RenderingServer.frame_post_draw
        var capture := root.get_texture().get_image()
        var colored := 0
        for y in range(0, capture.get_height(), 16):
            for x in range(0, capture.get_width(), 16):
                var pixel := capture.get_pixel(x, y)
                if max(pixel.r, max(pixel.g, pixel.b)) - min(pixel.r, min(pixel.g, pixel.b)) > 0.05:
                    colored += 1
        if colored < 100:
            push_error("MAP_SMOKE: Terrain capture is blank or uncolored")
            quit(1)
            return
        capture.save_png("res://../.tools/python-terrain.png")
        fixture.call("dim_explored")
        view.queue_redraw()
        await process_frame
        await process_frame
        await RenderingServer.frame_post_draw
        var dimmed := root.get_texture().get_image()
        var before_light := 0.0
        var after_light := 0.0
        for y in range(0, capture.get_height(), 16):
            for x in range(0, capture.get_width(), 16):
                var before := capture.get_pixel(x, y)
                var after := dimmed.get_pixel(x, y)
                before_light += before.r + before.g + before.b
                after_light += after.r + after.g + after.b
        if after_light <= 0.0 or after_light >= before_light * 0.8 or view.call("fog_count") <= 0:
            push_error("MAP_SMOKE: Explored terrain did not dim correctly")
            quit(1)
            return
        dimmed.save_png("res://../.tools/python-fog.png")
        fixture.call("restore_sight")
    if not fixture.call("show_overlay_fixture"):
        quit(1)
        return
    view.queue_redraw()
    await process_frame
    await process_frame
    if "--capture" in OS.get_cmdline_user_args():
        await RenderingServer.frame_post_draw
        root.get_texture().get_image().save_png("res://../.tools/python-overlay-fixture.png")
    view.call("pan", 100.0, 50.0)
    view.call("zoom_at", 0.5, 400.0, 300.0)
    await process_frame
    await process_frame
    if view.call("draw_count") <= 0:
        quit(1)
        return
    print("MAP_SMOKE: PASS — Python terrain, rivers, vegetation, relief, improvements, resources, cities, city labels, units, and fog draw, pan, and zoom")
    view.queue_free()
    fixture.queue_free()
    await process_frame
    quit(0)
