extends SceneTree

func _initialize() -> void:
    run.call_deferred()

func check(ok: bool, message: String) -> bool:
    if not ok:
        push_error(message)
        quit(1)
    return ok

func run() -> void:
    root.size = Vector2i(1152, 768)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    var game: Node = shell.game
    var dir := OS.get_environment("OPENCIV3_TEST_OLD_AUTHORED")
    var fixture: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(dir.path_join("expected.json")))
    var prefix := OS.get_environment("OPENCIV3_TEST_OLD_CAPTURE")
    for version in [34, 37]:
        var file := dir.path_join("authored-v%d.c7py" % version)
        var opened: String = shell.open_campaign(file)
        if not check(opened.is_empty(), file + ": " + opened):
            return
        var city: Dictionary = JSON.parse_string(game.city_interface(int(fixture.city)))
        if not check(int(city.food.consumed) == 3 * int(city.population)
                and city.buildings.any(func(building): return building.name == "The Great Library"),
                "The old catalog lost its custom rule or the Great Library"):
            return
        var wonders: String = game.advisor_interface("wonders", "")
        if not check("The Great Library" in wonders and "Roma" in wonders,
                "The restored wonder did not reach the Wonders report: " + wonders):
            return
        game.command("select %d" % int(fixture.worker))
        var worker: Dictionary = JSON.parse_string(game.unit_interface())
        if not check(worker.can_work and not worker.can_found, "The old Worker orders were not restored"):
            return
        game.command("select %d" % int(fixture.settler))
        var settler: Dictionary = JSON.parse_string(game.unit_interface())
        if not check(settler.can_found, "The old Settler could not found a city"):
            return
        if not prefix.is_empty() and DisplayServer.get_name() != "headless":
            shell.open_domestic_city(int(fixture.city))
            for _frame in 5:
                await process_frame
            await RenderingServer.frame_post_draw
            var image := root.get_texture().get_image()
            if not check(image.save_png("%s-%d.png" % [prefix, version]) == OK,
                    "Could not capture the restored authored city"):
                return
            shell.native_interface.close_city()
        var path: String = shell.campaign_save_path()
        var saved: String = game.save_game(path)
        if not check(saved.begins_with("Saved "), saved):
            return
        opened = shell.open_campaign(path)
        DirAccess.remove_absolute(ProjectSettings.globalize_path(path))
        if not check(opened.is_empty() and city == JSON.parse_string(game.city_interface(int(fixture.city))),
                "The restored rules did not survive reloading: " + opened):
            return
        print("AUTHORED_LEGACY PASS v", version)
    quit()
