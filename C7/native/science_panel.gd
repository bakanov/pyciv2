extends RefCounted

const ERAS := ["Ancient", "Middle", "Industrial", "Modern"]
const RESEARCH_SUMMARY_MIN_WIDTH := 600.0
class TechnologyButton extends Button:
    var entry_for: Callable

    func _get_tooltip(_at_position: Vector2) -> String:
        var entry: Dictionary = entry_for.call()
        var summary: String = str(entry.get("article", "")).get_slice("\n\n", 0)
        return tooltip_text if summary.is_empty() else tooltip_text + "\n\n" + summary


const TONES := {
    "known": Color("#141a64"),
    "in_progress": Color("#243b76"),
    "queued": Color("#243b76"),
    "possible": Color("#323e1d"),
    "blocked": Color("#413a31"),
}

var articles: Dictionary = {}


func show_prompt(interface: Control, data: Dictionary, feedback: String) -> void:
    var menu: CenterContainer = interface.advisor_popup("Science Advisor", "SCIENCE", int(data.era), 0)
    var free := int(data.free) > 0
    menu.body.add_child(menu.label("Choose a free advance." if free else "What shall we research next?"))
    var options := OptionButton.new()
    options.name = "ResearchPromptChoices"
    options.fit_to_longest_item = false
    options.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    menu.style_button(options)
    for choice in data.choices:
        var caption: String = choice.name
        if not free:
            if choice.turns == null:
                caption += " (—)"
            else:
                var turns := int(choice.turns)
                caption += " (%d turn%s)" % [turns, "" if turns == 1 else "s"]
        options.add_item(caption, int(choice.id))
    menu.body.add_child(options)
    if not feedback.is_empty():
        menu.body.add_child(menu.label(feedback, 13))
    var apply: Button = menu.action(menu.footer, "Claim Discovery" if free else "Set Research", func():
        interface.shell.confirm_research_prompt(data, options.get_selected_id()))
    apply.name = "ConfirmResearchPrompt"
    var picture: Button = menu.action(menu.footer, "Big Picture", func():
        interface.shell.open_research_picture(data, options.get_selected_id()))
    picture.name = "ResearchBigPicture"
    bind_escape(menu.action(menu.footer, "Later", interface.hide))


func bind_escape(button: Button) -> void:
    var escape := InputEventAction.new()
    escape.action = &"ui_cancel"
    button.shortcut = Shortcut.new()
    button.shortcut.events = [escape]


func show(interface: Control, data: Dictionary, layout: int, feedback: String, offset: Vector2i) -> void:
    var menu: CenterContainer = interface.menu_frame("Science Advisor", 1024.0)
    var era: int = data.era
    var names: Array = ERAS
    var era_name: String = names[era] if era < names.size() else "Era %d" % (era + 1)
    var head := texture(interface, "Art/SmallHeads/popupSCIENCE.pcx",
        Rect2(1, (int(data.player_era) + 1) * 150 - 110, 149, 110))
    if head != null:
        var portrait := image(head)
        portrait.name = "SciencePortrait"
        portrait.custom_minimum_size = Vector2(70, 52)
        menu.header.add_child(portrait)

    var toolbar := HBoxContainer.new()
    menu.body.add_child(toolbar)
    var previous: Button = menu.action(toolbar, "Previous Era", interface.shell.show_research.bind(era - 1, layout))
    previous.name = "PreviousEra"
    previous.tooltip_text = "Previous Era"
    previous.disabled = era <= 0
    var heading: Label = menu.label(era_name, 18)
    heading.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    heading.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    heading.name = "ScienceEra"
    toolbar.add_child(heading)
    var following: Button = menu.action(toolbar, "Next Era", interface.shell.show_research.bind(era + 1, layout))
    following.name = "NextEra"
    following.tooltip_text = "Next Era"
    following.disabled = era + 1 >= int(data.era_count)

    var cards: Array = data.cards
    var boxes: Array[Rect2] = []
    var crowded := false
    for card in cards:
        var bounds := Rect2(Vector2(card.x, card.y), card_region(interface, era, card).size)
        if not Rect2(0, 0, 1024, 710).encloses(bounds):
            crowded = true
        for other in boxes:
            if other.intersects(bounds):
                crowded = true
        boxes.append(bounds)
    var grid := crowded if layout < 0 else layout == 1
    var toggle: Button = menu.action(toolbar, "Show Tree" if grid else "Show Grid",
        interface.shell.show_research.bind(era, 0 if grid else 1))
    toggle.name = "ScienceLayout"

    var scroll := ScrollContainer.new()
    scroll.name = "TechnologyScroll"
    scroll.follow_focus = true
    scroll.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED if grid else ScrollContainer.SCROLL_MODE_AUTO
    var summary := BoxContainer.new()
    menu.body.add_child(summary)
    summary.add_theme_constant_override("separation", 8)
    var status := HFlowContainer.new()
    status.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    status.add_theme_constant_override("h_separation", 8)
    summary.add_child(status)
    var caption: Label = menu.label("Current Research", 14)
    caption.autowrap_mode = TextServer.AUTOWRAP_OFF
    status.add_child(caption)
    var current: Label = menu.label(data.current, 14)
    current.name = "CurrentResearch"
    current.autowrap_mode = TextServer.AUTOWRAP_OFF
    current.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    current.custom_minimum_size.x = 104.0
    current.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    current.tooltip_text = current.text
    status.add_child(current)
    if int(data.free) > 0:
        var count := int(data.free)
        var discoveries: Label = menu.label("1 free discovery" if count == 1 else "%d free discoveries" % count, 14)
        discoveries.autowrap_mode = TextServer.AUTOWRAP_OFF
        status.add_child(discoveries)

    var options: OptionButton = interface.add_menu_options(menu,
        interface.shell.get_node("CanvasLayer/AdvisorPanel/ResearchOptions"), "No technology available", menu.footer)
    options.name = "ResearchChoices"
    options.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    var free := int(data.free) > 0
    var planning: bool = free and not interface.shell.research_picture.is_empty()
    var action := "Plan Research" if planning else "Claim Discovery" if free else "Set Research"
    var apply: Button = menu.action(menu.footer, action, func():
        if options.selected >= 0:
            choose(interface, data, options.get_selected_id(), false, layout, scroll))
    apply.name = "ApplyResearchChoice"
    apply.disabled = options.disabled
    apply.size_flags_horizontal = Control.SIZE_SHRINK_END
    apply.custom_minimum_size.x = 112.0

    var advice := feedback
    if advice.is_empty():
        advice = "Select research or Shift-click to queue. Right-click a technology for its Civilopedia entry."
    if data.choices.is_empty() and feedback.is_empty():
        advice = "Right-click a technology for its Civilopedia entry."
    var compact_advice := advice
    if feedback.is_empty() and not data.choices.is_empty():
        compact_advice = "Shift-click to queue. Right-click for Civilopedia."
    var hint: Label = menu.label(advice, 13)
    hint.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    summary.add_child(hint)
    var fit_summary := func():
        var compact := summary.size.x < RESEARCH_SUMMARY_MIN_WIDTH
        summary.vertical = compact
        caption.text = "Research" if compact else "Current Research"
        hint.text = compact_advice if compact else advice
        previous.text = "Previous" if summary.size.x < 400.0 else "Previous Era"
        following.text = "Next" if summary.size.x < 400.0 else "Next Era"
    summary.resized.connect(fit_summary, Object.CONNECT_DEFERRED)
    fit_summary.call_deferred()
    menu.body.add_child(scroll)
    menu.resized.connect(size_tree.bind(menu, scroll), Object.CONNECT_DEFERRED)
    menu.body.resized.connect(size_tree.bind(menu, scroll), Object.CONNECT_DEFERRED)
    summary.minimum_size_changed.connect(size_tree.bind(menu, scroll), Object.CONNECT_DEFERRED)
    size_tree.call_deferred(menu, scroll)

    if cards.is_empty():
        scroll.add_child(menu.label("No technologies in this era."))
    elif grid:
        var flow := HFlowContainer.new()
        flow.name = "TechnologyGrid"
        flow.size_flags_horizontal = Control.SIZE_EXPAND_FILL
        flow.add_theme_constant_override("h_separation", 6)
        flow.add_theme_constant_override("v_separation", 6)
        scroll.add_child(flow)
        for card in cards:
            flow.add_child(make_card(interface, menu, scroll, data, card, layout))
        flow.minimum_size_changed.connect(size_tree.bind(menu, scroll), Object.CONNECT_DEFERRED)
    else:
        var tree := Control.new()
        tree.name = "TechnologyTree"
        tree.custom_minimum_size = Vector2(1024, 710)
        scroll.add_child(tree)
        var era_key := era_name.to_lower()
        var path: String = interface.shell.hud_art.get("advisors", {}).get("science", {}).get("background", {}).get(era_key, {}).get("path", "")
        var art := texture(interface, path)
        if art != null:
            var background := image(art)
            background.stretch_mode = TextureRect.STRETCH_KEEP
            background.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
            tree.add_child(background)
        # Keep the scenario artwork and cards in the same authored coordinate space.
        for index in cards.size():
            var button := make_card(interface, menu, scroll, data, cards[index], layout)
            tree.add_child(button)
            button.position = boxes[index].position
        for bounds in boxes:
            tree.custom_minimum_size = tree.custom_minimum_size.max(bounds.end)
    restore_scroll.call_deferred(scroll, offset)

    var close: Button = menu.action(menu.footer, "Claim and Close" if planning else "Close",
        interface.shell.close_research_picture.bind(data))
    close.name = "CloseScienceAdvisor"
    close.size_flags_horizontal = Control.SIZE_SHRINK_END
    close.custom_minimum_size.x = 130.0 if planning else 70.0
    bind_escape(close)


func size_tree(menu: CenterContainer, scroll: ScrollContainer) -> void:
    if menu.is_queued_for_deletion():
        return
    var available: float = menu.body_height_limit()
    var gap: int = menu.body.get_theme_constant("separation")
    for child in menu.body.get_children():
        if child != scroll:
            available -= child.get_combined_minimum_size().y + gap
    available = clampf(available, 100.0, 710.0)
    var flow := scroll.get_node_or_null("TechnologyGrid") as HFlowContainer
    if flow != null:
        available = minf(available, maxf(120.0, flow.get_combined_minimum_size().y + 6.0))
    scroll.custom_minimum_size.y = available


func restore_scroll(scroll: ScrollContainer, offset: Vector2i) -> void:
    scroll.scroll_horizontal = offset.x
    scroll.scroll_vertical = offset.y


func image(art: Texture2D) -> TextureRect:
    var view := TextureRect.new()
    view.texture = art
    view.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
    view.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
    view.mouse_filter = Control.MOUSE_FILTER_IGNORE
    return view


func texture(interface: Control, path: String, crop := Rect2(), shadows := false) -> Texture2D:
    if path.is_empty():
        return null
    var resolved: String = interface.shell.game.resolve_campaign_asset(path.replace("\\", "/"))
    return interface.atlas.load_classic(path if resolved.is_empty() else resolved, crop, shadows, false)


func card_region(interface: Control, era: int, card: Dictionary) -> Rect2:
    var state: String = "in_progress" if card.state == "queued" else card.state
    var era_key: String = str(ERAS[mini(era, ERAS.size() - 1)]).to_lower()
    var spec: Dictionary = interface.shell.hud_art.get("tech_boxes", {}).get(state, {}).get(era_key, {}).get(card.size, {})
    var region: Array = spec.get("crop_region", [0, 0, 163, 82])
    return Rect2(region[0], region[1], region[2], region[3])


func make_card(interface: Control, menu: CenterContainer, scroll: ScrollContainer,
        data: Dictionary, card: Dictionary, layout: int) -> Button:
    var button := TechnologyButton.new()
    button.entry_for = article_entry.bind(interface, str(card.key))
    button.name = "Technology_%d" % int(card.id)
    var region := card_region(interface, int(data.era), card)
    button.custom_minimum_size = region.size
    button.size = region.size
    button.tooltip_text = str(card.caption) + str(card.tooltip).trim_prefix(card.name)
    menu.style_button(button)
    var art := texture(interface, "Art/Advisors/techboxes.pcx", region, true)
    if art != null:
        var style := StyleBoxTexture.new()
        style.texture = art
        style.set_content_margin_all(0)
        button.add_theme_stylebox_override("normal", style)
        for tone in ["hover", "pressed"]:
            var highlighted := style.duplicate() as StyleBoxTexture
            highlighted.modulate_color = Color(1.13, 1.13, 1.13)
            button.add_theme_stylebox_override(tone, highlighted)
    var caption: Label = menu.label(card.caption, 11)
    caption.add_theme_color_override("font_color", TONES[card.state])
    caption.mouse_filter = Control.MOUSE_FILTER_IGNORE
    caption.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    caption.max_lines_visible = 2
    caption.clip_text = true
    caption.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    caption.position = Vector2(11, 8)
    caption.size = Vector2(region.size.x - 22, 28)
    button.add_child(caption)
    var icon := texture(interface, card.icon, Rect2(), true)
    if icon != null:
        var tech := image(icon)
        tech.position = Vector2(12, 36)
        tech.size = Vector2(32, 32)
        button.add_child(tech)
    var columns := maxi(1, floori((region.size.x - 54) / 25.0))
    var rows := 2 if card.size == "large" else 1
    var placed := 0
    for effect in card.effects:
        if placed == columns * rows:
            break
        var effect_art := effect_texture(interface, effect)
        if effect_art == null:
            continue
        var icon_view := image(effect_art)
        icon_view.position = Vector2(51 + placed % columns * 25, 36 + floori(float(placed) / columns) * 25)
        icon_view.size = Vector2(24, 24)
        button.add_child(icon_view)
        if effect[0] == "obsolete":
            var cross: Label = menu.label("×", 16)
            cross.mouse_filter = Control.MOUSE_FILTER_IGNORE
            cross.add_theme_color_override("font_color", Color.DARK_RED)
            icon_view.add_child(cross)
        placed += 1
    if card.optional:
        var marker := texture(interface, "Art/Advisors/non_required.pcx", Rect2(), true)
        if marker != null:
            var mark := image(marker)
            mark.position = Vector2(region.size.x - 23, 0)
            mark.size = Vector2(20, 20)
            button.add_child(mark)
        button.tooltip_text += "\nOptional for era advancement"
    button.pressed.connect(func():
        if card.selectable:
            choose(interface, data, int(card.id), Input.is_key_pressed(KEY_SHIFT), layout, scroll))
    button.gui_input.connect(func(event: InputEvent):
        if event is InputEventMouseButton and event.pressed and event.button_index == MOUSE_BUTTON_RIGHT:
            button.accept_event()
            article(interface, card))
    return button


func effect_texture(interface: Control, effect: Array) -> Texture2D:
    if effect[0] == "worker":
        return interface.shell.hud_texture(interface.shell.hud_art.get("ui", {}).get("unit_control", {})
            .get(effect[3], {}).get("normal", {}))
    var index := int(effect[2])
    if index < 0:
        return null
    match effect[0]:
        "unit":
            return texture(interface, "Art/Units/units_32.pcx",
                Rect2(1 + index % 14 * 33, 1 + floori(index / 14.0) * 33, 32, 32), true)
        "building", "obsolete":
            return texture(interface, "Art/city screen/buildings-small.pcx", Rect2(33, 33 + index * 33, 32, 32), true)
        "resource":
            return texture(interface, "Art/resources.pcx",
                Rect2(index % 6 * 50, floori(index / 6.0) * 50, 50, 50))
    return null


func choose(interface: Control, data: Dictionary, id: int, append: bool, scroll_layout: int,
        scroll: ScrollContainer) -> void:
    var offset := Vector2i(scroll.scroll_horizontal, scroll.scroll_vertical)
    var message: String = interface.shell.choose_science(data, id, append)
    interface.shell.show_research(int(data.era), scroll_layout, message, offset)


func article_entry(interface: Control, key: String) -> Dictionary:
    if key.is_empty():
        return {}
    if not articles.has(key):
        var value: Variant = JSON.parse_string(interface.shell.game.science_article(key))
        articles[key] = value if value is Dictionary else {}
    return articles[key]


func article(interface: Control, card: Dictionary) -> void:
    var entry := article_entry(interface, str(card.key))
    var dialog := AcceptDialog.new()
    dialog.name = "ScienceCivilopedia"
    dialog.title = entry.get("title", "") if not str(entry.get("title", "")).is_empty() else card.name
    var content := RichTextLabel.new()
    content.text = entry.get("article", "")
    if content.text.is_empty():
        content.text = "No Civilopedia entry is available.\n\n" + str(card.tooltip)
    dialog.add_child(content)
    interface.add_child(dialog)
    dialog.confirmed.connect(dialog.queue_free)
    dialog.canceled.connect(dialog.queue_free)
    dialog.popup_centered(Vector2i(mini(560, int(interface.size.x) - 48), mini(420, int(interface.size.y) - 48)))
