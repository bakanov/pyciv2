extends Control

const PRODUCTION_PICKER = preload("res://UIElements/production_picker.tscn")
const MENU_FRAME = preload("res://native/menu_frame.gd")
const CITY_SCREEN = preload("res://native/city_screen.gd")
const TRADE_PANEL = preload("res://native/trade_panel.gd")
const HARBOR_ORDERS = preload("res://native/harbor_order_board.gd")
const HARBOR_MARKETPLACE = preload("res://native/harbor_marketplace.gd")
const HARBOR_EXCHANGE = preload("res://native/harbor_exchange_panel.gd")
const TREATY_PANEL = preload("res://native/treaty_panel.gd")
const REPORTS_PANEL = preload("res://native/reports_panel.gd")
const SCIENCE_PANEL = preload("res://native/science_panel.gd")
const DOMESTIC_PANEL = preload("res://native/domestic_panel.gd")
const UNIT_ORDER_PANEL = preload("res://native/unit_order_panel.gd")

var shell: Node
var atlas: Node
var displayed_city := -1
var popup_art: Texture2D
var palace_menu: CenterContainer
var palace_canvas: Control


func _ready() -> void:
    atlas = shell.hud_atlas
    mouse_filter = Control.MOUSE_FILTER_IGNORE
    resized.connect(size_palace)


func _input(event: InputEvent) -> void:
    if not is_visible_in_tree() or displayed_city < 0 or not event is InputEventKey or event.echo:
        return
    for child in get_children():
        if child is Window and child.visible:
            return
    if event.is_action_pressed("ui_cancel", false, true):
        close_city()
    elif event.is_action_pressed("ui_left", false, true):
        browse_city(-1)
    elif event.is_action_pressed("ui_right", false, true):
        browse_city(1)
    else:
        return
    get_viewport().set_input_as_handled()


func classic(path: String, crop := Rect2()) -> Texture2D:
    return atlas.call("load_classic", path, crop, true, false)


func campaign_texture(path: String, crop := Rect2(), shadows := false) -> Texture2D:
    var resolved: String = shell.game.resolve_campaign_asset(path)
    return atlas.load_classic(path if resolved.is_empty() else resolved, crop, shadows, false)


func citizen_texture(era: int, citizen: int, mood: int, laborer: bool) -> Texture2D:
    era = clampi(era, 0, 3)
    var crop := Rect2(1 + 50 * era, 801 + maxi(0, citizen - 1) * 50, 48, 48)
    if laborer:
        var mood_rows := [0, 1, 3]
        crop = Rect2(1, 1 + (4 * era + mood_rows[clampi(mood, 0, 2)]) * 50, 48, 48)
    return campaign_texture("Art/SmallHeads/popHeads.pcx", crop, true)


func clear_panel() -> void:
    displayed_city = -1
    for child in get_children():
        if child == palace_menu:
            palace_canvas.clear_preview()
            palace_menu.hide()
            continue
        remove_child(child)
        child.queue_free()
    visible = true


func options_for(source: OptionButton) -> OptionButton:
    var options := OptionButton.new()
    for index in source.item_count:
        options.add_item(source.get_item_text(index), source.get_item_id(index))
        options.set_item_metadata(index, source.get_item_metadata(index))
    options.select(source.selected)
    options.item_selected.connect(func(index): source.select(index))
    return options


func add_menu_options(menu: CenterContainer, source: OptionButton, empty: String, parent: Container = null) -> OptionButton:
    var options := options_for(source)
    options.fit_to_longest_item = false
    options.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    options.custom_minimum_size.y = 36
    menu.style_button(options)
    options.disabled = options.item_count == 0
    if options.disabled:
        options.text = empty
    var row: Container = menu.body if parent == null else parent
    row.add_child(options)
    return options


func show_worker_orders(report: Dictionary) -> void:
    UNIT_ORDER_PANEL.new().show_workers(self, report)


func show_special_orders(report: Dictionary) -> void:
    UNIT_ORDER_PANEL.new().show_special_orders(self, report)


func submit_special_order(action: String, quote: Dictionary) -> void:
    var message: String = shell.submit_unit_order(action, -1, quote, Vector2i.ZERO, "")
    if not message.is_empty():
        show_report("Unit Order", message)


func request_unit_order(action: String, job := -1) -> void:
    var quote: Dictionary = JSON.parse_string(shell.game.advisor_interface("unit-order", "%s %d" % [action, job]))
    if quote.has("error"):
        show_report("Unit Order", str(quote.error))
        return
    var data: Dictionary = JSON.parse_string(shell.game.unit_interface())
    var point := Vector2i(int(data.x), int(data.y))
    if action == "work" and quote.replaced.is_empty():
        var message: String = shell.submit_unit_order(action, job, quote, point, "")
        if not message.is_empty():
            show_report("Worker Order", message)
        return
    UNIT_ORDER_PANEL.new().show_confirmation(self, action, job, quote, point)


func show_report(heading: String, report: String) -> void:
    var menu := menu_frame(heading.capitalize(), 560.0)
    menu.body.add_child(menu.label(report))
    menu.bind_cancel(menu.action(menu.footer, "Close", hide))


func unit_stack_texture(icon: int) -> Texture2D:
    return classic("Art/Units/units_32.pcx", Rect2(1 + icon % 14 * 33, 1 + icon / 14 * 33, 32, 32))


func building_texture(icon: int) -> Texture2D:
    if icon < 0:
        return null
    return classic("Art/city screen/buildings-small.pcx", Rect2(33, 33 + icon * 33, 32, 32))


func browse_city(direction: int) -> void:
    var cities = shell.get_node("CanvasLayer/AdvisorPanel/CitySelector")
    if cities.item_count == 0:
        return
    var current = max(0, cities.selected)
    shell.select_production_city((current + direction + cities.item_count) % cities.item_count)


func production_choice_icon(choice: Dictionary) -> Texture2D:
    if choice.kind == "unit":
        var icon = int(choice.icon)
        return classic("Art/Units/units_32.pcx", Rect2(1 + icon % 14 * 33, 1 + icon / 14 * 33, 32, 32))
    if choice.kind == "building":
        return building_texture(int(choice.icon))
    return classic("Art/city screen/CityIcons.pcx", Rect2(64, 2, 29, 29))


func show_production_menu(data: Dictionary, source: Control = null) -> void:
    if get_node_or_null("CityProductionPopup") != null:
        return
    var popup := PopupPanel.new()
    popup.name = "CityProductionPopup"
    popup.add_theme_stylebox_override("panel", StyleBoxEmpty.new())
    add_child(popup)
    create_production_picker(popup, data, shell.choose_city_production)
    popup.popup_hide.connect(popup.queue_free)
    var preferred := Vector2i(375, 357)
    if source == null:
        popup.popup_centered(preferred)
        return
    var menu := get_node("MenuFrame")
    var frame := menu.find_child("Frame", true, false) as Control
    var bounds := Rect2i(frame.get_global_rect().intersection(get_viewport_rect()).grow(-6.0))
    var button := Rect2i(source.get_global_rect())
    var gap := 6
    var above := button.position.y - gap - bounds.position.y
    var below := bounds.end.y - button.end.y - gap
    var opens_up := above >= preferred.y or above >= below
    var available := above if opens_up else below
    var popup_size := Vector2i(mini(preferred.x, bounds.size.x), mini(preferred.y, available))
    var x := clampi(button.end.x - popup_size.x, bounds.position.x, bounds.end.x - popup_size.x)
    var y := button.position.y - gap - popup_size.y if opens_up else button.end.y + gap
    popup.min_size = popup_size
    popup.popup_on_parent(Rect2i(Vector2i(x, y), popup_size))


func create_production_picker(parent: Node, data: Dictionary, choose: Callable) -> Panel:
    var menu := PRODUCTION_PICKER.instantiate() as Panel
    menu.name = "ProductionMenu"
    parent.add_child(menu)
    menu.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    menu.call("reset_choices")
    var choices: Array = data.production_choices
    var counts := {}
    for choice: Dictionary in choices:
        counts[choice.name] = counts.get(choice.name, 0) + 1
    for index in range(choices.size()):
        var choice: Dictionary = choices[index]
        var estimate := "Ongoing" if choice.kind == "wealth" else str(choice.turns)
        var details := str(choice.details)
        var caption := str(choice.name)
        if counts[choice.name] > 1:
            caption = details.substr(0, details.rfind(" · ")) if details.contains(" · ") else details
        menu.call("add_choice", index, caption, estimate, details, production_choice_icon(choice))
    menu.call("show_empty_if_needed")
    var city_id := int(data.id)
    var turn := int(data.turn)
    menu.connect("choice_selected", func():
        var index: int = menu.call("selected_index")
        if index >= 0 and index < choices.size():
            choose.call(city_id, turn, choices[index])
    )
    return menu


func close_city() -> void:
    visible = false
    displayed_city = -1
    shell.city_feedback = ""
    shell.get_node("CanvasLayer/GameHUD").visible = true


func show_city(data: Variant) -> void:
    var old_scroll := 0
    var old_menu := get_node_or_null("MenuFrame")
    if visible and data is Dictionary and displayed_city == int(data.id) and old_menu != null:
        old_scroll = old_menu.scroll_body().scroll_vertical
    shell.get_node("CanvasLayer/GameHUD").visible = false
    shell.advisor_panel.visible = false
    var title := str(data.name) if data is Dictionary else "City"
    if data is Dictionary and bool(data.get("is_village", false)):
        title += " · Village"
    var menu := menu_frame(title, 984.0)
    if not data is Dictionary:
        displayed_city = -1
        menu.body.add_child(menu.label("City information is unavailable."))
        menu.bind_cancel(menu.action(menu.footer, "Close", close_city))
        return
    displayed_city = int(data.id)
    var screen := CITY_SCREEN.new()
    screen.menu = menu
    screen.interface = self
    screen.shell = shell
    screen.build(data)
    if old_scroll > 0:
        var scroll: ScrollContainer = menu.scroll_body()
        await get_tree().process_frame
        await get_tree().process_frame
        if is_instance_valid(scroll):
            scroll.scroll_vertical = old_scroll


func city_command_report(command: String) -> String:
    var response: String = shell.game.command(command)
    var turn_marker := response.find(" | Turn ")
    if turn_marker >= 0:
        var status_line := response.rfind("\n", turn_marker)
        if status_line >= 0:
            return response.left(status_line)
    return response


func confirm_city_hurry(data: Dictionary, from_map := false) -> void:
    var city_id := int(data.id)
    var quote := city_command_report("hurrycost %d" % city_id)
    var dialog := ConfirmationDialog.new()
    dialog.name = "CityHurryConfirmation"
    dialog.title = "Hurry production"
    dialog.dialog_text = "%s — %s\n%s" % [data.name, data.production.name, quote.trim_prefix("Native command error: ")]
    var can_hurry := quote.begins_with("Hurry cost:")
    if can_hurry:
        dialog.ok_button_text = "Hurry"
    else:
        dialog.ok_button_text = "Close"
        dialog.get_cancel_button().hide()
    var parent: Node = shell if from_map else self
    parent.add_child(dialog)
    dialog.canceled.connect(dialog.queue_free)
    dialog.confirmed.connect(func():
        dialog.queue_free()
        if not can_hurry:
            return
        var latest = JSON.parse_string(shell.game.city_interface(city_id))
        if not latest is Dictionary or latest.turn != data.turn or latest.production.name != data.production.name:
            return
        if not from_map and shell.selected_city != city_id:
            return
        if city_command_report("hurrycost %d" % city_id) != quote:
            shell.report_city_action("The hurry cost changed.", from_map)
            return
        if from_map:
            shell.apply_map_hurry(city_id)
        else:
            shell.hurry_production()
    )
    dialog.popup_centered()


func show_domestic(data: Dictionary, open_government: bool) -> void:
    var menu := menu_frame("Domestic Advisor", 860.0)
    var panel := DOMESTIC_PANEL.new()
    menu.body.add_child(panel)
    panel.build(self, menu, data, open_government)


func modal_shade() -> void:
    var shade := ColorRect.new()
    shade.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    shade.color = Color(0.03, 0.02, 0.01, 0.76)
    add_child(shade)
    move_child(shade, 0)


func menu_frame(caption: String, width: float) -> CenterContainer:
    clear_panel()
    modal_shade()
    var menu := MENU_FRAME.new()
    menu.name = "MenuFrame"
    add_child(menu)
    menu.build(caption, width)
    return menu


func show_game_menu() -> void:
    var menu := menu_frame("Game Menu", 286.0)
    menu.action(menu.body, "Save Game", shell.open_save_dialog)
    menu.action(menu.body, "Load Game", shell.open_load_dialog)
    menu.action(menu.body, "Map Options", func(): show_map_options(true))
    menu.action(menu.body, "Advisors", show_advisors)
    if shell.unit_data.get("harbor_trade", false):
        menu.action(menu.body, "Harbor Exchange", show_harbor_exchange)
    var report_caption := "Turn Report (New)" if shell.turn_report_unread else "Turn Report"
    var report: Button = menu.action(menu.body, report_caption, show_turn_report)
    report.disabled = shell.turn_report.is_empty()
    if shell.unit_data.get("observer", false):
        if not is_instance_valid(shell.autopilot):
            if shell.observer_turns_remaining > 0:
                menu.action(menu.body, "Pause Fast Forward", pause_observer)
            elif shell.unit_data.get("observer_ready", false):
                menu.action(menu.body, "Fast Forward…", show_observer_setup.bind(false))
        menu.action(menu.body, "Resume Playing", shell.set_observer_mode.bind(false))
    elif shell.unit_data.get("active", false) and shell.unit_data.get("victory", {}).is_empty():
        menu.action(menu.body, "Observer Mode…", show_observer_setup.bind(true))
    menu.action(menu.body, "Preferences", func(): shell.show_preferences(self))
    menu.action(menu.body, "Keyboard Shortcuts", show_keyboard_shortcuts)
    menu.action(menu.body, "Return to Main Menu", func(): shell.confirm_leave_campaign(false))
    menu.action(menu.body, "Quit Game", func(): shell.confirm_leave_campaign(true))
    menu.action(menu.footer, "Resume Game", func(): visible = false)


func show_keyboard_shortcuts() -> void:
    var menu := menu_frame("Keyboard Shortcuts", 490.0)
    menu.body.add_child(menu.label("Step · Numpad 1–9 except 5, arrows, Home, End, PgUp, PgDn"))
    menu.body.add_child(menu.label("Pan · Arrows while observing or with no unit selected"))
    menu.body.add_child(menu.label("Go To · G    Rebase · R    Cancel targeting · Esc"))
    menu.body.add_child(menu.label("Found City or Bombard · B    Fortify · F    Center · C"))
    menu.body.add_child(menu.label("Automate · A    Explore · E    Disband · D    Wait · W    Next Unit · N"))
    menu.body.add_child(menu.label("Skip · Space or S    Next Turn · E with no unit selected"))
    menu.body.add_child(menu.label("Next Turn when no units need orders · Enter or Space"))
    menu.body.add_child(menu.label("Save · Ctrl+S    Load · Ctrl+L    Preferences · Ctrl+P"))
    menu.body.add_child(menu.label("Game Menu · Ctrl+M    Return to Main Menu · Ctrl+Q"))
    if shell.unit_data.get("harbor_trade", false):
        menu.body.add_child(menu.label("Harbor Exchange · Ctrl+T"))
    menu.body.add_child(menu.label("Map Grid · Ctrl+G    Unit Animations · Caps Lock"))
    menu.body.add_child(menu.label("City Screen · Left or Right to browse cities, Esc to close"))
    menu.action(menu.footer, "Back", show_game_menu)


func show_observer_setup(entering: bool) -> void:
    var menu := menu_frame("Observer Mode" if entering else "Fast Forward", 380.0)
    menu.body.add_child(menu.label("The AI plays every civilization. Enter 0 to advance one turn at a time."))
    var turns := SpinBox.new()
    turns.name = "ObserverTurns"
    turns.min_value = 0
    turns.max_value = 10000
    turns.value = 100
    turns.suffix = "turns"
    menu.body.add_child(turns)
    menu.action(menu.footer, "Cancel", show_game_menu)
    menu.action(menu.footer, "Observe" if entering else "Start", func():
        turns.apply()
        if entering:
            shell.set_observer_mode(true, int(turns.value))
        else:
            shell.observer_turns_remaining = int(turns.value)
            hide()
            shell.refresh_unit_hud()
    )


func pause_observer() -> void:
    shell.observer_turns_remaining = 0
    shell.refresh_unit_hud()
    show_game_menu()


func show_turn_report() -> void:
    shell.turn_report_unread = false
    show_report("Turn Report", shell.turn_report)


func show_advisors() -> void:
    var menu := menu_frame("Advisors", 470.0)
    var actions: GridContainer = menu.action_grid()
    menu.action(actions, "Domestic", shell.show_economy)
    menu.action(actions, "Science", shell.show_research)
    if shell.unit_data.get("harbor_trade", false):
        menu.action(actions, "Harbor Exchange", show_harbor_exchange.bind(-1, "shop", "advisors"))
        menu.action(actions, "Trade advisor", show_harbor_exchange.bind(-1, "advice", "advisors"))
    for page in ["trade", "military", "foreign", "culture", "wonders", "demographics"]:
        menu.action(actions, "Cultural" if page == "culture" else page.capitalize(),
            shell.show_civilization_report.bind(page))
    menu.action(menu.footer, "Back", show_game_menu)


func show_harbor_exchange(city_id := -1, page := "shop", return_to := "menu", venue_id := -1, origin_city := -1, quote := "") -> void:
    var origin := city_id if origin_city < 0 else origin_city
    var switch_desk := func(desk: String, destination: int, venue: int, offer := ""):
        show_harbor_exchange(destination, desk, return_to, venue, origin, offer)
    var query := func(request: String): return shell.game.advisor_interface("harbor-exchange", request)
    var changed := func(): shell.refresh_unit_hud()
    var heading := "Market orders" if page == "orders" else ("Trade advisor" if page == "advice" else "Harbor Exchange")
    if page == "recruitment":
        heading = "Recruit units"
    var menu := menu_frame(heading, 820.0 if page in ["orders", "advice"] else 956.0)
    var auxiliary := page in ["credit", "ledger", "markets", "warehouse", "recruitment"]
    if page in ["orders", "advice"]:
        var board := HARBOR_ORDERS.new()
        menu.body.add_child(board)
        board.build(menu, query, changed, switch_desk, city_id, venue_id, page, shell.acknowledge_trade_alert)
    elif auxiliary:
        var books := HARBOR_EXCHANGE.new()
        menu.body.add_child(books)
        books.build(menu, query, changed, city_id, page, switch_desk, venue_id, unit_stack_texture)
    else:
        var panel := HARBOR_MARKETPLACE.new()
        menu.body.add_child(panel)
        panel.build(menu, self, query, changed, switch_desk, city_id, venue_id, page == "food", quote)
    var close: Button
    if return_to == "city":
        close = menu.action(menu.footer, "Back to city", shell.open_domestic_city.bind(origin))
    elif return_to == "map":
        close = menu.action(menu.footer, "Back to map", hide)
    elif return_to == "advisors":
        close = menu.action(menu.footer, "Back to advisors", show_advisors)
    else:
        close = menu.action(menu.footer, "Back", show_game_menu)
    if not auxiliary and page not in ["orders", "advice"]: menu.bind_cancel(close)


func show_civilization_report(page: String, tab: String, data: Dictionary) -> void:
    REPORTS_PANEL.new().show_report(self, page, tab, data)


func show_palace() -> void:
    if palace_menu != null:
        clear_panel()
        modal_shade()
        palace_menu.show()
        return
    var canvas: Control = ClassDB.instantiate("PalaceCanvas")
    var error: String = canvas.configure(shell.game)
    if not error.is_empty():
        canvas.free()
        show_report("Palace unavailable", error)
        return
    palace_menu = menu_frame("Palace", 820.0)
    palace_canvas = canvas
    canvas.name = "PalaceCanvas"
    canvas.clip_contents = true
    palace_menu.body.add_child(canvas)
    canvas.mouse_exited.connect(canvas.clear_preview)
    size_palace()
    var styles: Array = canvas.styles()
    var group := ButtonGroup.new()
    for index in styles.size():
        var style: Dictionary = styles[index]
        var button := TextureButton.new()
        button.name = str(style.name)
        button.tooltip_text = str(style.name).capitalize()
        button.texture_normal = style.normal
        button.texture_hover = style.hover
        button.texture_pressed = style.pressed
        button.ignore_texture_size = true
        button.stretch_mode = TextureButton.STRETCH_KEEP_ASPECT_CENTERED
        button.custom_minimum_size.y = 42.0
        button.size_flags_horizontal = Control.SIZE_EXPAND_FILL
        button.toggle_mode = true
        button.button_group = group
        button.set_pressed_no_signal(index == 0)
        button.pressed.connect(canvas.activate_style.bind(index))
        palace_menu.footer.add_child(button)
    var close: Button = palace_menu.action(palace_menu.footer, "Close", func():
        canvas.clear_preview()
        visible = false
    )
    var escape := InputEventAction.new()
    escape.action = &"ui_cancel"
    close.shortcut = Shortcut.new()
    close.shortcut.events = [escape]


func size_palace() -> void:
    if palace_canvas == null:
        return
    var height := minf((size.x - 80.0) * 0.75, size.y - 155.0)
    palace_canvas.custom_minimum_size.y = maxf(80.0, height)
    palace_canvas.queue_redraw()


func reset_palace() -> void:
    if palace_menu != null:
        remove_child(palace_menu)
        palace_menu.queue_free()
        palace_menu = null
        palace_canvas = null


func show_victory_status(data: Dictionary) -> void:
    var menu := menu_frame("Victory Status", 750.0)
    var background := classic("Art/histograph-win5_final.pcx", Rect2(110, 30, 895, 700))
    menu.use_classic_frame(background, Vector2(42, 48))
    var standings := GridContainer.new()
    standings.columns = 3
    standings.add_theme_constant_override("h_separation", 14)
    standings.add_theme_constant_override("v_separation", 7)
    menu.body.add_child(standings)
    add_victory_row(menu, standings, ["To Win", str(data.civilization), "Top Rival"], 17)
    for section in data.sections:
        add_victory_row(menu, standings, [str(section[0]), "", ""], 18)
        for row in section[1]:
            var columns := PackedStringArray()
            for index in [0, 2, 4]:
                var name := str(row[index])
                var value := str(row[index + 1])
                columns.append((name + " " + value).strip_edges())
            add_victory_row(menu, standings, columns, 14)
    menu.action(menu.footer, "Space Race", show_space_race.bind(data))
    menu.bind_cancel(menu.action(menu.footer, "Close", hide))


func add_victory_row(menu: CenterContainer, standings: GridContainer, columns: PackedStringArray, font_size: int) -> void:
    for text in columns:
        var cell: Label = menu.label(text, font_size)
        cell.size_flags_horizontal = Control.SIZE_EXPAND_FILL
        standings.add_child(cell)


func show_space_race(data: Dictionary) -> void:
    var menu := menu_frame("Space Race", 560.0)
    var artwork := classic("Art/SpaceShip/SHIPbackground.pcx")
    add_menu_portrait(menu, artwork, "SpaceRaceArtwork", 185.0)
    for line in data.space_race:
        menu.body.add_child(menu.label(str(line)))
    menu.action(menu.footer, "Victory Status", shell.show_victory)
    var launch: Button = menu.action(menu.footer, "Launch Spaceship", shell.launch_spaceship)
    launch.disabled = not data.can_launch
    menu.bind_cancel(menu.action(menu.footer, "Close", hide))


func show_dawn(data: Dictionary) -> void:
    var menu := menu_frame("Dawn of Civilization", 560.0)
    if popup_art == null:
        popup_art = load_popup_art()
    menu.use_classic_frame(popup_art, Vector2(61, 44))
    var greeting: Label = menu.label("%s · %s leads %s" % [data.date, data.leader, data.civilization], 17)
    greeting.name = "DawnGreeting"
    menu.body.add_child(greeting)
    menu.body.add_child(menu.label("Your people have learned farming, road-building, and irrigation. They are ready to build their first city."))
    if not data.traits.is_empty():
        menu.body.add_child(menu.label("Traits · " + ", ".join(data.traits)))
    if not data.technologies.is_empty():
        var technologies: Label = menu.label("Starting technologies · " + ", ".join(data.technologies))
        technologies.name = "DawnTechnologies"
        menu.body.add_child(technologies)
    var button: Button = menu.action(menu.footer, "Begin", func():
        hide()
        shell.preview_audio("UI", "buttons.button_ok")
    )
    button.name = "BeginCivilization"
    button.grab_focus.call_deferred()


func show_victory_result(result: Dictionary) -> void:
    var menu := menu_frame("Victory" if result.human_won else "Game Over", 480.0)
    if popup_art == null:
        popup_art = load_popup_art()
    menu.use_classic_frame(popup_art, Vector2(61, 44))
    var description := "%s won by %s" % [result.name, result.kind]
    if result.turn != null:
        description += " on turn %d" % int(result.turn)
    menu.body.add_child(menu.label(description + ".\nThe final score is recorded even if you keep playing."))
    menu.action(menu.footer, "Return to Main Menu", shell.confirm_leave_campaign.bind(false))
    var keep_playing: Button = menu.action(menu.footer, "Keep Playing", func(): visible = false)
    keep_playing.grab_focus.call_deferred()


func advisor_popup(caption: String, advisor: String, era: int, mood: int) -> CenterContainer:
    var menu := menu_frame(caption, 390.0)
    if popup_art == null:
        popup_art = load_popup_art()
    menu.use_classic_frame(popup_art, Vector2(61, 44))
    var crop := Rect2(1 + mood * 150, (era + 1) * 150 - 110, 149, 110)
    var portrait: Texture2D = atlas.load_classic("Art/SmallHeads/popup%s.pcx" % advisor, crop, false, false)
    add_menu_portrait(menu, portrait, "PopupAdvisorPortrait", 110.0)
    return menu


func show_war_order(action: String, quote: Dictionary, confirm: Callable) -> void:
    var menu := advisor_popup("Foreign Advisor", "FOREIGN", int(quote.era), 1)
    var bombard := action == "bombard"
    var order := "Bombarding this target" if bombard else "Moving there"
    var warning: Label = menu.label("%s will declare war on %s. Proceed?" % [order, quote.opponent])
    warning.name = "WarOrderWarning"
    menu.body.add_child(warning)
    var cancel: Button = menu.action(menu.footer, "Cancel", hide)
    var escape := InputEventAction.new()
    escape.action = &"ui_cancel"
    cancel.shortcut = Shortcut.new()
    cancel.shortcut.events = [escape]
    cancel.grab_focus.call_deferred()
    var caption := "Declare War and Bombard" if bombard else "Declare War and Move"
    menu.action(menu.footer, caption, func():
        hide()
        confirm.call()
    )


func show_military_notice(event: Array, acknowledge: Callable) -> void:
    var menu := advisor_popup("Military Advisor", "MILITARY", int(event[2]), int(event[3]))
    menu.body.add_child(menu.label(str(event[1])))
    var button: Button = menu.action(menu.footer, "Continue", func():
        visible = false
        acknowledge.call()
    )
    button.grab_focus.call_deferred()


func show_riot_warning(warning: Dictionary) -> void:
    var menu := advisor_popup("Domestic Advisor", "DOMESTIC", int(warning.era), 1)
    menu.body.add_child(menu.label("The governor of %s needs help to prevent a riot. End the turn anyway?" % warning.name))
    var cancel: Button = menu.action(menu.footer, "Keep Playing", func(): visible = false)
    var escape := InputEventAction.new()
    escape.action = &"ui_cancel"
    cancel.shortcut = Shortcut.new()
    cancel.shortcut.events = [escape]
    menu.action(menu.footer, "End Turn", func():
        visible = false
        shell.confirm_riot_warning(int(warning.turn))
    )
    cancel.grab_focus.call_deferred()


func load_popup_art() -> Texture2D:
    var sheet := classic("Art/popupborders.pcx")
    if sheet == null:
        return null
    var source := sheet.get_image()
    if source.get_width() < 436 or source.get_height() < 135:
        return null
    # The original nine patches have one-pixel gutters.
    var patches := Image.create_empty(183, 132, false, Image.FORMAT_RGBA8)
    for row in 3:
        for column in 3:
            var region := Rect2i(251 + column * 62, 1 + row * 45, 61, 44)
            patches.blit_rect(source, region, Vector2i(column * 61, row * 44))
    return ImageTexture.create_from_image(patches)


func show_map_options(from_game_menu := false) -> void:
    var menu := menu_frame("Map Options", 390.0)
    var map: Node = shell.game.get_node("Map")
    menu.body.add_child(menu.label(shell.game.map_options_report()))
    var grid := CheckButton.new()
    grid.name = "ShowGrid"
    grid.text = "Show grid (Ctrl+G)"
    grid.button_pressed = shell.show_map_grid
    menu.style_button(grid)
    menu.body.add_child(grid)
    grid.toggled.connect(shell.set_map_grid)
    if shell.unit_data.get("observer", false):
        var coordinates := CheckButton.new()
        coordinates.name = "TileCoordinates"
        coordinates.text = "Show tile coordinates"
        coordinates.button_pressed = map.shows_tile_coordinates()
        menu.style_button(coordinates)
        menu.body.add_child(coordinates)
        coordinates.toggled.connect(map.set_tile_coordinates)
    var resources := CheckButton.new()
    resources.name = "ShowResources"
    resources.text = "Show undiscovered resources"
    resources.button_pressed = shell.show_undiscovered_resources
    menu.style_button(resources)
    menu.body.add_child(resources)
    resources.toggled.connect(shell.set_map_resources)
    var animations := CheckButton.new()
    animations.name = "AnimateUnits"
    animations.text = "Animate units"
    animations.button_pressed = shell.animate_units
    menu.style_button(animations)
    menu.body.add_child(animations)
    animations.toggled.connect(shell.set_unit_animations)
    var zoom: Button = menu.action(menu.body, "", shell.toggle_map_zoom)
    zoom.name = "MapZoom"
    zoom.text = "Toggle zoom (Z) · %d%%" % roundi(map.map_zoom() * 100.0)
    zoom.pressed.connect(func(): zoom.text = "Toggle zoom (Z) · %d%%" % roundi(map.map_zoom() * 100.0))
    menu.action(menu.body, "Map Report", func(): shell.show_advisor("map"))
    if from_game_menu:
        menu.action(menu.footer, "Back", show_game_menu)
    menu.action(menu.footer, "Close", func(): visible = false)


func show_science(data: Dictionary, layout: int, feedback: String, offset: Vector2i) -> void:
    SCIENCE_PANEL.new().show(self, data, layout, feedback, offset)


func show_research_prompt(data: Dictionary, feedback: String) -> void:
    SCIENCE_PANEL.new().show_prompt(self, data, feedback)


func contact_civilization() -> String:
    var options = shell.get_node("CanvasLayer/AdvisorPanel/ContactOptions")
    if options.selected < 0:
        return ""
    return str(options.get_item_metadata(options.selected))


func add_menu_portrait(menu: CenterContainer, value: Texture2D, node_name: String, height: float) -> void:
    if value == null:
        return
    var image := TextureRect.new()
    image.name = node_name
    image.texture = value
    image.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
    image.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
    image.custom_minimum_size.y = height
    menu.body.add_child(image)


func add_diplomacy_portrait(menu: CenterContainer, leader: Dictionary) -> void:
    if leader.is_empty():
        return
    var era := int(leader.era)
    var path: String = leader.portrait
    var value: Texture2D
    if path.is_empty():
        value = atlas.load_leader(leader.race, era)
    else:
        value = campaign_texture(path.replace("\\", "/"), Rect2(era * 115, 115, 115, 115))
    add_menu_portrait(menu, value, "DiplomacyPortrait", 164.0)
    if not str(leader.leader).is_empty():
        var caption: Label = menu.label(str(leader.leader))
        caption.name = "DiplomacyLeader"
        caption.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
        menu.body.add_child(caption)


func show_diplomacy(data: Dictionary) -> void:
    var options := shell.get_node("CanvasLayer/AdvisorPanel/ContactOptions") as OptionButton
    var contact: Dictionary = data.contacts[options.selected] if options.selected >= 0 else {}
    var title := "Diplomacy" if contact.is_empty() else "Diplomacy with %s" % contact.name
    var menu := menu_frame(title, 430.0)
    add_diplomacy_portrait(menu, contact)
    var contacts := add_menu_options(menu, options, "No civilizations met")
    contacts.name = "DiplomacyContact"
    contacts.item_selected.connect(func(_index): shell.show_diplomacy())
    var met := not contact.is_empty()
    var at_war: bool = contact.get("at_war", false)
    var refuses: bool = met and not contact.accepts_contact
    var active := met and bool(data.active)
    var status_text := ""
    if contact.get("locked_war", false):
        status_text = "This scenario locks these civilizations at war."
    elif contact.get("locked_peace", false):
        status_text = "These civilizations are permanent allies in this scenario."
    elif refuses:
        status_text = "Their leader refuses to negotiate."
    if not status_text.is_empty():
        var status: Label = menu.label(status_text)
        status.name = "DiplomacyStatus"
        menu.body.add_child(status)
    var actions: GridContainer = menu.action_grid()
    var negotiation := "Negotiate Peace" if at_war else "Negotiate Trade"
    if refuses:
        negotiation = "Request an Audience"
    var negotiate: Button = menu.action(actions, negotiation, show_negotiation)
    var partner_name := str(contact.get("name", ""))
    var peace_action: Callable = show_experimental_treaties.bind(partner_name, "peace") if shell.experimental_ai else shell.sign_peace
    var passage_action: Callable = show_experimental_treaties.bind(partner_name, "passage") if shell.experimental_ai else shell.grant_passage
    var peace: Button = menu.action(actions, "Sign Peace", peace_action)
    var war: Button = menu.action(actions, "Declare War",
        show_diplomatic_war_warning.bind(str(contact.get("name", "")), int(data.turn), int(data.era)))
    var passage: Button = menu.action(actions, "Right of Passage", passage_action)
    if shell.experimental_ai:
        var treaties: Button = menu.action(actions, "Treaties & Loans", show_experimental_treaties.bind(partner_name, ""))
        treaties.disabled = not active or refuses
    negotiate.disabled = not active
    peace.disabled = not active or not at_war or refuses
    war.disabled = not active or at_war or bool(contact.get("locked_peace", false))
    passage.disabled = not active or refuses or at_war
    if not shell.experimental_ai:
        passage.disabled = not active or not bool(contact.get("can_offer_passage", false))
    menu.action(menu.footer, "Close", func(): visible = false)


func show_diplomatic_war_warning(civilization: String, turn: int, era: int) -> void:
    var menu := advisor_popup("Military Advisor", "MILITARY", era, 1)
    var warning: Label = menu.label("Declare war on %s?" % civilization)
    warning.name = "DiplomaticWarWarning"
    menu.body.add_child(warning)
    var cancel: Button = menu.action(menu.footer, "Cancel", shell.show_diplomacy.bind(civilization))
    var escape := InputEventAction.new()
    escape.action = &"ui_cancel"
    cancel.shortcut = Shortcut.new()
    cancel.shortcut.events = [escape]
    cancel.grab_focus()
    menu.action(menu.footer, "Confirm Declaration", func():
        if menu.is_visible_in_tree():
            shell.confirm_diplomatic_war(civilization, turn)
    )


func show_negotiation() -> void:
    open_trade(contact_civilization(), false)


func show_trade_offer() -> void:
    open_trade("", true)


func show_experimental_treaties(civilization: String, preferred: String) -> void:
    var terms: Dictionary = JSON.parse_string(shell.game.advisor_interface("experimental-treaties", civilization))
    var menu := menu_frame("Treaties with %s" % civilization, 570.0)
    add_diplomacy_portrait(menu, JSON.parse_string(shell.game.advisor_interface("diplomacy-leader", civilization)))
    if terms.has("error"):
        menu.body.add_child(menu.label(str(terms.error)))
        menu.action(menu.footer, "Back to Diplomacy", shell.show_diplomacy.bind(civilization))
        return
    var panel := TREATY_PANEL.new()
    panel.name = "TreatyPanel"
    menu.add_child(panel)
    panel.build(self, menu, terms, preferred)


func show_treaty_agreement(civilization: String, description: String) -> void:
    var menu := menu_frame("Agreement Signed", 450.0)
    menu.body.add_child(menu.label(description))
    menu.action(menu.footer, "Back to Diplomacy", shell.show_diplomacy.bind(civilization))


func open_trade(civilization: String, incoming: bool) -> void:
    var terms: Dictionary = JSON.parse_string(shell.game.trade_options(civilization))
    if terms.has("experimental_treaty"):
        var treaty: Dictionary = terms.experimental_treaty
        var offer := menu_frame("Treaty Offer from %s" % treaty.name, 480.0)
        add_diplomacy_portrait(offer, JSON.parse_string(shell.game.advisor_interface("diplomacy-leader", str(treaty.name))))
        offer.body.add_child(offer.label(str(treaty.description)))
        offer.action(offer.footer, "Decline", finish_trade.bind("decline"))
        offer.action(offer.footer, "Accept", finish_trade.bind("accept"))
        return
    if terms.has("error"):
        var unavailable := menu_frame("Trade Offer" if incoming else "Negotiations", 460.0)
        unavailable.body.add_child(unavailable.label(str(terms.error)))
        if incoming:
            unavailable.body.add_child(unavailable.label(shell.advisor_report.text))
            unavailable.action(unavailable.footer, "Decline", finish_trade.bind("decline"))
            unavailable.action(unavailable.footer, "Accept", finish_trade.bind("accept"))
        else:
            unavailable.action(unavailable.footer, "Back to Diplomacy", shell.show_diplomacy)
        return
    var title := "%s proposes a trade" % terms.name if incoming else "Trade with %s" % terms.name
    var menu := menu_frame(title, 640.0)
    add_diplomacy_portrait(menu, JSON.parse_string(shell.game.advisor_interface("diplomacy-leader", str(terms.name))))
    var panel := TRADE_PANEL.new()
    menu.add_child(panel)
    panel.build(self, menu, terms)


func show_trade_agreement(terms: Dictionary) -> void:
    var menu := menu_frame("Agreement Accepted", 430.0)
    add_diplomacy_portrait(menu, JSON.parse_string(shell.game.advisor_interface("diplomacy-leader", str(terms.name))))
    menu.body.add_child(menu.label("The agreement with %s is in effect." % terms.name))
    if terms.incoming:
        menu.action(menu.footer, "Continue", finish_trade.bind("decline"))
    else:
        menu.action(menu.footer, "Back to Diplomacy", shell.show_diplomacy)
        menu.action(menu.footer, "Close", func(): visible = false)


func finish_trade(action: String) -> void:
    visible = false
    shell.respond_to_trade(action)
