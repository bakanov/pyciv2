extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func run_test() -> void:
    assert(not ClassDB.class_exists("CSharpScript"))
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
    var probe := Node.new()
    probe.set_script(load("res://Tests/SaveGameSmoke.py"))
    root.add_child(probe)
    if not probe.call("run"):
        push_error("SAVEGAME_SMOKE: Python snapshot did not round-trip")
        quit(1)
        return
    print("SAVEGAME_SMOKE: PASS — compressed Rome snapshot, typed reconstruction, RNG, human turn, and state validation")
    quit(0)
