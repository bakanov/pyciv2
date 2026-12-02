extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func click_button(button: Button) -> void:
    var center := button.get_global_rect().get_center()
    if button.get_window() != root:
        center += Vector2(button.get_window().position)
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = center
        event.global_position = event.position
        event.button_index = MOUSE_BUTTON_LEFT
        event.pressed = pressed
        root.push_input(event, true)
        await process_frame

func press_key(key: Key) -> void:
    for pressed in [true, false]:
        var event := InputEventKey.new()
        event.keycode = key
        event.physical_keycode = key
        event.pressed = pressed
        root.push_input(event, true)
        await process_frame

func playing_original_ui_cue(relative_path: String) -> bool:
    var file: String = root.get_node("GlobalSingleton").call("ResolveAudioFile", relative_path)
    if file.is_empty():
        return false
    var expected := AudioStreamWAV.load_from_file(file, {"edit/loop_mode": 1})
    if expected == null:
        return false
    for channel in root.get_node("GlobalAudioManager").get_children():
        if channel is AudioStreamPlayer and channel.bus == &"UI" and channel.playing:
            var sample := channel.stream as AudioStreamWAV
            if sample != null and sample.data == expected.data:
                return true
    return false

func run_test() -> void:
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
    var settings := root.get_node("GlobalSingleton")
    settings.call("SetResearchPrompt", true)
    var probe := Node.new()
    probe.set_script(load("res://Tests/HumanUnitSmoke.py"))
    root.add_child(probe)
    var game: Node = load("res://PythonGame.tscn").instantiate()
    root.add_child(game)
    current_scene = game
    for frame in range(20):
        await process_frame
        if game.call("awaiting_human"):
            break
    var dialog := game.get_node("Research") as ConfirmationDialog
    var choices := dialog.get_node("Contents/Form/Technology") as OptionButton
    if not dialog.visible or choices.item_count == 0 or dialog.get_node("Contents/Portrait").texture == null:
        push_error("HUMAN_RESEARCH_SMOKE: Turn-start Science Advisor missing choices or the original portrait")
        quit(1)
        return
    assert(playing_original_ui_cue("Sounds/PopupInfo.wav"))
    assert("turn" in choices.get_item_text(choices.selected))
    var background := dialog.get_node("Contents/Background") as NinePatchRect
    assert(background.texture.get_size() == Vector2(183, 132))
    assert(dialog.position.x + dialog.size.x >= root.size.x - 12)
    await RenderingServer.frame_post_draw
    assert(background.get_global_rect().encloses(dialog.get_ok_button().get_global_rect()))
    root.get_texture().get_image().save_png("res://../.tools/python-research.png")
    await click_button(dialog.get_node("Contents/Form/BigPicture"))
    var advisor := game.get_node("HUD/ScienceAdvisor") as Control
    assert(advisor.visible and not dialog.visible)
    await click_button(advisor.get_node("Background/Close"))
    assert(not advisor.visible and dialog.visible)
    var target := choices.get_selected_id()
    await click_button(dialog.get_ok_button())
    if dialog.visible or not probe.call("research_selected", target):
        push_error("HUMAN_RESEARCH_SMOKE: Research selection failed")
        quit(1)
        return
    probe.call("grant_free_discovery")
    settings.call("SetResearchPrompt", false)
    change_scene_to_file("res://PythonGame.tscn")
    for frame in range(30):
        await process_frame
        if current_scene != null and current_scene.call("awaiting_human"):
            break
    game = current_scene
    dialog = game.get_node("Research") as ConfirmationDialog
    choices = dialog.get_node("Contents/Form/Technology") as OptionButton
    target = choices.get_selected_id()
    if not dialog.visible or dialog.ok_button_text != "Claim Discovery":
        push_error("HUMAN_RESEARCH_SMOKE: Free discovery must appear when ordinary prompts are disabled")
        quit(1)
        return
    await click_button(dialog.get_node("Contents/Form/BigPicture"))
    advisor = game.get_node("HUD/ScienceAdvisor") as Control
    assert(advisor.visible and not dialog.visible)
    await press_key(KEY_F4)
    var foreign := game.get_node("HUD/ForeignAdvisor") as Control
    assert(foreign.visible and not advisor.visible and not probe.call("discovery_claimed", target))
    await press_key(KEY_ESCAPE)
    assert(not foreign.visible and not game.get_node("QuitGame").visible)
    if not probe.call("discovery_claimed", target):
        push_error("HUMAN_RESEARCH_SMOKE: Free discovery not applied")
        quit(1)
        return
    assert(not dialog.visible)
    await click_button(game.get_node("HUD/Bar/Research"))
    assert(dialog.visible and dialog.get_node("Contents/Form/Status").text.begins_with("Current research:"))
    await click_button(dialog.get_cancel_button())
    assert(not dialog.visible)
    game.call("toggle_observer")
    var observer := game.get_node("Observer") as ConfirmationDialog
    assert(observer.visible and playing_original_ui_cue("Sounds/PopupAdvisor.wav"))
    observer.hide()
    await process_frame
    await click_button(game.get_node("HUD/Bar/EndTurn"))
    var riot := game.get_node("CityRiotWarning") as ConfirmationDialog
    assert(riot.visible and "Roma" in riot.get_node("Contents/Message").text and game.call("awaiting_human"))
    assert(riot.get_node("Contents/Background").texture != null and riot.get_node("Contents/Portrait").texture != null)
    assert(riot.get_cancel_button().has_focus())
    await click_button(riot.get_cancel_button())
    assert(not riot.visible and game.call("awaiting_human"))
    await click_button(game.get_node("HUD/Bar/EndTurn"))
    assert(riot.visible and game.call("awaiting_human"))
    await click_button(riot.get_ok_button())
    if dialog.visible or game.call("awaiting_human"):
        push_error("HUMAN_RESEARCH_SMOKE: End Turn Anyway did not end the turn")
        quit(1)
        return
    print("HUMAN_RESEARCH_SMOKE: PASS — turn-start research, science tree, free advance, and end-turn riot warning")
    quit(0)
