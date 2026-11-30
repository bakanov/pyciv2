extends SceneTree


func _initialize() -> void:
    var game = ClassDB.instantiate("PythonGame")
    if game == null:
        push_error("PythonGame native class is unavailable")
        quit(1)
        return
    root.add_child(game)
    print(game.native_status())
    for method in game.get_method_list():
        if "campaign" in method.name or "play" in method.name or "status" in method.name:
            print(method.name)
    game.queue_free()
    quit()
