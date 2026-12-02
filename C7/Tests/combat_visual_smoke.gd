extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func wait_for_action(map: Node, unit_id: int, action: String) -> bool:
    for frame in range(600):
        if current_scene.call("has_failed"):
            push_error(current_scene.get_node("Notice").dialog_text)
            quit(1)
            return false
        if map.call("unit_playback_action", unit_id) == action and map.call("animation_frame", unit_id) >= 0:
            return true
        await process_frame
    push_error("COMBAT_VISUAL_SMOKE: unit " + str(unit_id) + " never drew " + action)
    quit(1)
    return false

func wait_for_end(game: Node) -> bool:
    for frame in range(600):
        if not game.call("playing_unit_animation"):
            return true
        await process_frame
    push_error("COMBAT_VISUAL_SMOKE: playback did not end")
    quit(1)
    return false

func hold_animation_skip(held: bool) -> void:
    var key := InputEventKey.new()
    key.physical_keycode = KEY_SHIFT
    key.pressed = held
    Input.parse_input_event(key)

func run_test() -> void:
    var fixture := Node.new()
    fixture.set_script(load("res://Tests/MapFixture.py"))
    root.add_child(fixture)
    assert(fixture.call("prepare"))
    var combat := Node.new()
    combat.set_script(load("res://Tests/CombatVisualSmoke.py"))
    root.add_child(combat)
    combat.call("prepare")
    change_scene_to_file("res://PythonGame.tscn")
    for frame in range(30):
        await process_frame
        if current_scene != null and current_scene.call("awaiting_human"):
            break
    var game := current_scene
    var map := game.get_node("Map")
    assert(game.call("awaiting_human"))

    for turn in range(2):
        var attacker: int = combat.call("attacker", turn)
        var defender: int = combat.call("defender", turn)
        assert(game.call("selected_unit") == attacker)
        var step: Vector2 = combat.call("direction", turn)
        game.call("step_unit", int(step.x), int(step.y))
        if not await wait_for_action(map, attacker, "ATTACK1"):
            return
        assert(map.call("unit_playback_action", defender) == "ATTACK1" and map.call("animation_frame", defender) >= 0)
        var casualty := defender if turn == 0 else attacker
        assert(not combat.call("alive", casualty))
        game.get_node("HUD/Bar/EndTurn").emit_signal("pressed")
        assert(game.call("awaiting_human"))
        if not await wait_for_action(map, casualty, "DEATH"):
            return
        if turn == 0:
            assert(map.call("unit_playback_action", attacker) == "VICTORY")
            var original_effects := 0
            for child in root.get_node("GlobalAudioManager").get_children():
                if child is AudioStreamPlayer and child.bus == "Sfx" and child.stream is AudioStreamWAV:
                    original_effects += 1
            assert(original_effects >= 2)
            await RenderingServer.frame_post_draw
            root.get_texture().get_image().save_png("res://../.tools/python-combat-death.png")
        if not await wait_for_end(game):
            return
        assert(map.call("unit_playback_action", casualty) == "" and map.call("animation_frame", casualty) < 0)

    var bombardier: int = combat.call("attacker", 2)
    var target_unit: int = combat.call("defender", 2)
    assert(game.call("selected_unit") == bombardier)
    var bombard := game.get_node("HUD/Units/Bombard") as TextureButton
    assert(bombard.visible and not bombard.disabled and bombard.texture_normal != null)
    var tile: Vector2 = combat.call("target", 2)
    var rival_name: String = combat.call("bombard_rival_name")
    game.call("contact_tile", int(tile.x), int(tile.y))
    var diplomacy := game.get_node("Diplomacy") as AcceptDialog
    assert(diplomacy.visible and rival_name in diplomacy.title)
    diplomacy.get_node("Contents/Action").emit_signal("pressed")
    var declaration := diplomacy.get_node("Confirm") as ConfirmationDialog
    var military := declaration.get_node("Contents/Portrait") as TextureRect
    assert(declaration.visible and declaration.title == "Military Advisor" and military.texture != null)
    assert(rival_name in declaration.get_node("Contents/Message").text)
    declaration.get_cancel_button().emit_signal("pressed")
    await process_frame
    assert(not declaration.visible and diplomacy.visible and not combat.call("bombard_war_declared"))
    diplomacy.get_ok_button().emit_signal("pressed")
    await process_frame

    bombard.emit_signal("pressed")
    map.call("center_tile", int(tile.x), int(tile.y))
    var point: Vector2 = map.call("tile_screen_position", int(tile.x), int(tile.y))
    var shot := InputEventMouseButton.new()
    shot.position = point
    shot.global_position = point
    shot.button_index = MOUSE_BUTTON_LEFT
    shot.pressed = true
    root.push_input(shot, true)
    var war := game.get_node("WarOrder") as ConfirmationDialog
    var message: String = war.get_node("Contents/Message").text
    var foreign := war.get_node("Contents/Portrait") as TextureRect
    assert(war.visible and war.title == "Foreign Advisor" and foreign.texture != null)
    assert(foreign.texture.get_image().get_data() != military.texture.get_image().get_data())
    assert("Bombarding" in message and rival_name in message)
    assert(not combat.call("bombard_war_declared") and combat.call("alive", target_unit))
    war.get_cancel_button().emit_signal("pressed")
    await process_frame
    assert(not war.visible and not combat.call("bombard_war_declared"))
    assert(combat.call("alive", target_unit) and game.call("selected_unit") == bombardier)
    bombard.emit_signal("pressed")
    root.push_input(shot, true)
    assert(war.visible and war.ok_button_text == "Declare War and Bombard")
    war.get_ok_button().emit_signal("pressed")
    assert(combat.call("bombard_war_declared"))
    if not await wait_for_action(map, bombardier, "ATTACK1"):
        return
    assert(not combat.call("alive", target_unit) and map.call("unit_playback_action", target_unit) == "DEFAULT")
    for frame in range(600):
        if map.call("combat_effect") != "":
            break
        await process_frame
    assert(str(map.call("combat_effect")).begins_with("hit"))
    await RenderingServer.frame_post_draw
    root.get_texture().get_image().save_png("res://../.tools/python-combat-bombard.png")
    if not await wait_for_action(map, target_unit, "DEATH"):
        return
    hold_animation_skip(true)
    for frame in range(3):
        await process_frame
    if game.call("playing_unit_animation"):
        push_error("COMBAT_VISUAL_SMOKE: holding Shift did not skip the active replay")
        quit(1)
        return
    assert(not map.call("unit_animations_enabled"))
    assert("Unit animations: On" in map.call("map_options"))
    hold_animation_skip(false)
    await process_frame
    assert(map.call("unit_animations_enabled"))

    var skip := InputEventAction.new()
    skip.action = "toggle_animations"
    skip.pressed = true
    root.push_input(skip, true)
    if not await wait_for_end(game):
        return
    assert("Unit animations: Off" in map.call("map_options"))
    hold_animation_skip(true)
    await process_frame
    assert(not map.call("unit_animations_enabled"))
    hold_animation_skip(false)
    await process_frame
    assert(not map.call("unit_animations_enabled"))
    print("COMBAT_VISUAL_SMOKE: PASS — original clips and WAVs, both melee outcomes, bombardment diplomacy and impacts, fast-forward")
    quit(0)
