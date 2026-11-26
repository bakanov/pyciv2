extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func run_test() -> void:
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
    var probe := Node.new()
    probe.set_script(load("res://Tests/SaveGameSmoke.py"))
    root.add_child(probe)
    probe.call("block_autosave_folder")
    var game: Node = load("res://PythonGame.tscn").instantiate()
    root.add_child(game)
    current_scene = game
    for frame in range(20):
        await process_frame
        if game.call("awaiting_human"):
            break
    if not game.call("awaiting_human") or game.call("has_failed"):
        push_error("AUTOSAVE_FAILURE_SMOKE: autosave error stopped gameplay")
        quit(1)
        return
    if not "Autosave failed" in game.get_node("HUD/Units/UnitStatus").text:
        push_error("AUTOSAVE_FAILURE_SMOKE: autosave error was not reported")
        quit(1)
        return
    if game.get_node("HUD/Bar/EndTurn").disabled:
        push_error("AUTOSAVE_FAILURE_SMOKE: player lost control")
        quit(1)
        return
    print("AUTOSAVE_FAILURE_SMOKE: PASS — filesystem failure reported while human gameplay remains active")
    quit(0)
