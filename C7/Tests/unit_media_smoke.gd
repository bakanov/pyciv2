extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func run_test() -> void:
    var probe := Node.new()
    probe.set_script(load("res://Tests/UnitMediaSmoke.py"))
    root.add_child(probe)
    if not probe.call("run"):
        push_error("UNIT_MEDIA_SMOKE: failed")
        quit(1)
        return
    print("UNIT_MEDIA_SMOKE: PASS — Python unit textures and cache invalidation")
    probe.queue_free()
    await process_frame
    quit(0)
