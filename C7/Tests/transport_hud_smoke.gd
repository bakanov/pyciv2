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
    probe.set_script(load("res://Tests/TransportSmoke.py"))
    root.add_child(probe)
    probe.call("prepare_transport")
    change_scene_to_file("res://PythonGame.tscn")
    for frame in range(30):
        await process_frame
        if current_scene != null and current_scene.call("awaiting_human"):
            break
    assert(current_scene.call("selected_unit") == probe.call("selected_id"))
    var button := current_scene.get_node("HUD/Units/TransportOrder") as Button
    var cargo := current_scene.get_node("HUD/Units/Cargo") as OptionButton
    assert(button.visible and button.text == "Load")
    assert(cargo.visible and cargo.item_count == 2)
    cargo.select(1)
    var chosen := cargo.get_item_id(1)
    button.emit_signal("pressed")
    assert(button.visible and button.text == "Unload")
    assert(cargo.visible and cargo.item_count == 2)
    assert(cargo.get_item_id(0) == chosen)
    cargo.emit_signal("item_selected", 0)
    assert(current_scene.call("selected_unit") == cargo.get_item_id(0))
    button.emit_signal("pressed")
    assert(not button.visible and cargo.item_count == 1)
    print("TRANSPORT HUD PASS")
    quit()
