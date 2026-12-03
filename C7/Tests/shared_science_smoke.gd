extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func settle() -> void:
    for frame in range(5):
        await process_frame


func capture(name: String) -> void:
    var destination := OS.get_environment("OPENCIV3_SCIENCE_CHECK")
    if not destination.is_empty() and DisplayServer.get_name() != "headless":
        RenderingServer.force_draw()
        root.get_texture().get_image().save_png(destination.path_join(name + ".png"))


func check_compact_science(interface: Control) -> bool:
    var body := interface.find_child("BodyScroll", true, false) as ScrollContainer
    var tech := interface.find_child("TechnologyScroll", true, false) as ScrollContainer
    var footer := interface.find_child("Footer", true, false) as Container
    var visible_tree := body.get_global_rect().intersection(tech.get_global_rect())
    var footer_bounds := footer.get_global_rect()
    if not check(visible_tree.size.y >= 125.0 and root.get_visible_rect().encloses(footer_bounds),
            "The compact Science Advisor exposed only %s of the technology area" % str(visible_tree)):
        return false
    for control: Control in footer.get_children():
        if not check(footer_bounds.encloses(control.get_global_rect()), "A science action left its footer"):
            return false
    return true


func check_free_discovery(shell: Node, fixture: String) -> bool:
    var game: Node = shell.game
    var loaded: String = game.load_game(fixture)
    if not check(loaded.begins_with("Loaded "), loaded):
        return false
    var science: Dictionary = JSON.parse_string(game.advisor_interface("science", "-1"))
    var iron := -1
    var state := ""
    for card in science.cards:
        if card.name == "Iron Working":
            iron = int(card.id)
            state = card.state
    if not check(int(science.free) == 1 and iron >= 0 and state == "blocked",
            "The fixture must offer one free discovery and have Iron Working blocked"):
        return false
    var feedback: String = shell.choose_science(science, iron, true)
    var planned: Dictionary = JSON.parse_string(game.advisor_interface("science", "-1"))
    if not check(int(planned.free) == 1 and planned.queue.has(float(iron)), feedback):
        return false
    feedback = shell.choose_science(planned, iron, false)
    var updated: Dictionary = JSON.parse_string(game.advisor_interface("science", "-1"))
    for card in updated.cards:
        if int(card.id) == iron:
            if not check(int(updated.free) == 0 and card.state == "known", feedback + " " + str(card.state)):
                return false
            return await check_free_picture(shell, fixture, iron)
    return check(false, "Iron Working was absent after the free discovery")


func check_free_picture(shell: Node, fixture: String, iron: int) -> bool:
    root.size = Vector2i(400, 420)
    var error: String = shell.open_campaign(fixture)
    if not check(error.is_empty(), error):
        return false
    await settle()
    var interface: Control = shell.native_interface
    var picture := interface.find_child("ResearchBigPicture", true, false) as Button
    var choices := interface.find_child("ResearchPromptChoices", true, false) as OptionButton
    if not check(picture != null and choices != null and choices.get_item_index(iron) == -1,
            "The free-discovery prompt should offer immediate choices and the full technology tree"):
        return false
    var frame := interface.find_child("Frame", true, false) as Control
    var portrait := interface.find_child("PopupAdvisorPortrait", true, false) as TextureRect
    if not check(frame.get_global_rect().encloses(picture.get_global_rect())
            and portrait != null and portrait.texture != null,
            "The original advisor portrait and Big Picture button should fit the research prompt"):
        return false
    capture("science-free-prompt")
    picture.pressed.emit()
    await settle()
    if not check_compact_science(interface):
        return false
    capture("science-free-compact")
    var target := interface.find_child("Technology_%d" % iron, true, false) as Button
    if not check(target != null, "Iron Working is missing from the Big Picture"):
        return false
    target.pressed.emit()
    await settle()
    var game: Node = shell.game
    var plan: Dictionary = JSON.parse_string(game.advisor_interface("science", "-1"))
    var bronze := -1
    for card in plan.cards:
        if card.name == "Bronze Working":
            bronze = int(card.id)
    if not check(int(plan.free) == 1 and not plan.queue.is_empty() and int(plan.queue[0]) == bronze
            and plan.queue.has(float(iron)), "The technology tree spent the free discovery before closing"):
        return false
    capture("science-free-plan")
    var close := interface.find_child("CloseScienceAdvisor", true, false) as Button
    if not check(close != null and close.text == "Claim and Close" and close.size.x >= 130.0,
            "The advisor must show the full claim action at compact width"):
        return false
    close.pressed.emit()
    await settle()
    var claimed: Dictionary = JSON.parse_string(game.advisor_interface("science", "-1"))
    for card in claimed.cards:
        if int(card.id) == bronze:
            return check(int(claimed.free) == 0 and card.state == "known" and int(claimed.current_id) == iron,
                    "Closing the advisor must claim the queue head and continue to Iron Working")
    return check(false, "Bronze Working is missing after the free discovery")


func run() -> void:
    root.size = Vector2i(1152, 768)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    shell.start_new_campaign("Rome", "Chieftain")
    var interface: Control = shell.native_interface
    shell.show_research()
    await settle()
    var original: Dictionary = JSON.parse_string(shell.game.advisor_interface("science", "-1"))
    var masonry := -1
    var bronze := -1
    var key := ""
    for card in original.cards:
        if card.name == "Masonry":
            masonry = int(card.id)
            key = card.key
        elif card.name == "Bronze Working":
            bronze = int(card.id)
    if not check(masonry >= 0 and bronze >= 0, "Missing Ancient technologies"):
        return
    capture("science-start")
    var card_button := interface.find_child("Technology_%d" % masonry, true, false) as Button
    if not check(card_button != null and not card_button.tooltip_text.is_empty(), "Missing Masonry card"):
        return
    card_button.pressed.emit()
    await settle()
    var current: Dictionary = JSON.parse_string(shell.game.advisor_interface("science", "-1"))
    if not check(int(current.current_id) == masonry, "Masonry card did not change live research: " + str(current.current)):
        return
    var message: String = shell.choose_science(current, bronze, true)
    var queued: Dictionary = JSON.parse_string(shell.game.advisor_interface("science", "-1"))
    if not check(int(queued.current_id) == masonry and queued.queue.has(float(bronze)),
            "Queue did not preserve Masonry and append Bronze Working: " + message + " " + str(queued.queue)):
        return
    var stale: String = shell.game.command("research-choice %d normal %d select" %
        [int(queued.turn) + 1, bronze])
    if not check("Research choices changed" in stale, "The game accepted an obsolete choice: " + stale):
        return
    var extension := ".c7py" if OS.has_environment("OPENCIV3_REFERENCE_ROOT") else ".c7native"
    var saved := "user://science-test" + extension
    if not check(shell.game.save_game(saved).begins_with("Saved "), "Failed to save the research queue"):
        return
    shell.game.load_game(saved)
    var restored: Dictionary = JSON.parse_string(shell.game.advisor_interface("science", "-1"))
    if not check(restored.get("current_id") == queued.current_id and restored.get("queue") == queued.queue,
            "The research queue changed after loading"):
        return
    shell.show_research()
    await settle()
    var before_layout := interface.find_child("TechnologyGrid", true, false) != null
    interface.find_child("ScienceLayout", true, false).pressed.emit()
    await settle()
    if not check(before_layout != (interface.find_child("TechnologyGrid", true, false) != null),
            "The layout toggle did not switch between the tree and grid"):
        return
    if interface.find_child("TechnologyTree", true, false) != null:
        var tree_scroll := interface.find_child("TechnologyScroll", true, false) as ScrollContainer
        if not check(tree_scroll.size.y >= 300.0, "Too little of the technology tree is visible at desktop size"):
            return
    var apply := interface.find_child("ApplyResearchChoice", true, false) as Button
    if not check(apply.size.x >= 90.0, "The set-research footer button is too narrow"):
        return
    capture("science-alternate")
    var next := interface.find_child("NextEra", true, false) as Button
    next.pressed.emit()
    await settle()
    if not check(interface.find_child("ScienceEra", true, false).text == "Middle", "Era navigation failed"):
        return
    var previous := interface.find_child("PreviousEra", true, false) as Button
    previous.pressed.emit()
    await settle()
    var entry: Dictionary = JSON.parse_string(shell.game.science_article(key))
    if not check(not str(entry.get("article", "")).is_empty(), "Could not read the Masonry Civilopedia entry"):
        return
    var click := InputEventMouseButton.new()
    click.button_index = MOUSE_BUTTON_RIGHT
    click.pressed = true
    card_button = interface.find_child("Technology_%d" % masonry, true, false)
    card_button.gui_input.emit(click)
    await settle()
    var dialog := interface.find_child("ScienceCivilopedia", true, false) as AcceptDialog
    if not check(dialog != null and dialog.visible, "Right-click did not open the Civilopedia"):
        return
    dialog.confirmed.emit()
    root.size = Vector2i(640, 420)
    shell.show_research(0, 0)
    await settle()
    var frame := interface.find_child("Frame", true, false) as Control
    var scroll := interface.find_child("TechnologyScroll", true, false) as ScrollContainer
    var outer_scroll := interface.find_child("BodyScroll", true, false) as ScrollContainer
    var visible_tree := outer_scroll.get_global_rect().intersection(scroll.get_global_rect())
    if not check(frame.get_global_rect().encloses(visible_tree) and visible_tree.size.y >= 140.0
            and scroll.get_h_scroll_bar().visible, ("Too little of the tree is visible within the narrow frame %s %s %s" % [visible_tree, frame.get_global_rect(), scroll.get_h_scroll_bar().visible])):
        return
    capture("science-narrow")
    root.size = Vector2i(400, 420)
    await settle()
    if not check_compact_science(interface):
        return
    capture("science-compact")
    var fixture := OS.get_environment("OPENCIV3_TEST_FREE_RESEARCH")
    if not fixture.is_empty() and not await check_free_discovery(shell, fixture):
        return
    print("SHARED_SCIENCE %s %s %s" % [queued.current, str(queued.queue), str(entry.article).sha256_text()])
    quit()
