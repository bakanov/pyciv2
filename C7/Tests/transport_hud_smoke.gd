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
    var load_button := current_scene.get_node("HUD/Units/Load") as TextureButton
    var unload_button := current_scene.get_node("HUD/Units/Unload") as TextureButton
    var cargo := current_scene.get_node("HUD/Units/Cargo") as OptionButton
    var transport := current_scene.get_node("HUD/Transport") as TextureRect
    var roster := transport.get_node("Roster/Grid") as GridContainer
    assert(load_button.visible and load_button.texture_normal != null and not unload_button.visible)
    assert(cargo.visible and cargo.item_count == 2 and not transport.visible)
    cargo.select(1)
    var chosen := cargo.get_item_id(1)
    load_button.emit_signal("pressed")
    assert(unload_button.visible and unload_button.texture_normal != null and not load_button.visible)
    assert(not cargo.visible and transport.visible and transport.texture != null and roster.get_child_count() == 2)
    var carrier := roster.get_child(0) as Button
    var passenger := roster.get_child(1) as Button
    assert(carrier.name == "Unit%d" % chosen)
    assert(carrier.get_node("Picture").texture != null and passenger.get_node("Picture").texture != null)
    assert(carrier.get_node("Clothing").texture != null and passenger.get_node("Clothing").texture != null)
    assert(passenger.get_theme_stylebox("normal").bg_color.a > 0)
    var map := current_scene.get_node("Map")
    var centered: Rect2 = map.call("minimap_view")
    map.call("pan", 160.0, 40.0)
    assert(map.call("minimap_view") != centered)
    carrier.pressed.emit()
    carrier = roster.get_child(0) as Button
    assert(current_scene.call("selected_unit") == chosen and carrier.get_theme_stylebox("normal").bg_color.a > 0)
    assert(map.call("minimap_view") == centered)
    unload_button.emit_signal("pressed")
    assert(not load_button.visible and not unload_button.visible and roster.get_child_count() == 1)
    print("TRANSPORT HUD PASS")
    quit()
