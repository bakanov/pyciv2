extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func run_test() -> void:
    assert(not ClassDB.class_exists("CSharpScript"))
    var probe := Node.new()
    probe.set_script(load("res://Tests/HeightMapSmoke.py"))
    root.add_child(probe)
    if not probe.call("run"):
        push_error("HEIGHT_MAP_SMOKE: embedded Python differs from legacy reference")
        quit(1)
        return
    print("HEIGHT_MAP_SMOKE: PASS — legacy generation vectors; shapes, vegetation, starting locations and barbarian camps")
    quit(0)
