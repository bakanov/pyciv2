extends VBoxContainer

const INCOME := ["From cities", "From tax collectors", "From other civilizations", "Interest"]
const EXPENSES := ["Science", "Entertainment", "Corruption", "Maintenance", "Unit support", "To other civilizations"]
const SIDE_BY_SIDE_MIN_WIDTH := 640.0
const COLUMNS := [
    ["City", "", 90],
    ["Food eaten · Surplus", "full_food", 40],
    ["Shields lost · Usable", "good_shield", 40],
    ["Commerce lost · Usable", "good_gold", 40],
    ["Maintenance", "maintenance", 36],
    ["Happy · Content", "happy_face", 42],
    ["Science", "beaker", 34],
    ["Taxes", "treasury", 33],
    ["Citizens", "", 76],
    ["Production", "", 86],
]

var interface: Control
var menu: CenterContainer
var current: Dictionary
var income: Array[Label]
var expenses: Array[Label]
var ledger: Label
var rates := {}
var rate_labels := {}
var rate_buttons: Array[Button] = []
var government: Button
var research: Label
var feedback: Label
var table: GridContainer


func build(host: Control, frame: CenterContainer, data: Dictionary, open_government: bool) -> void:
    interface = host
    menu = frame
    add_theme_constant_override("separation", 10)
    var era := clampi(int(data.era), 0, 3)
    var portrait: Texture2D = interface.campaign_texture("Art/SmallHeads/popupDOMESTIC.pcx", Rect2(1, era * 150 + 40, 149, 110))
    if portrait != null:
        var head := texture_view(portrait, Vector2(70, 52))
        head.name = "DomesticPortrait"
        menu.header.add_child(head)
    # Use the open parchment and border below the original fixed-position controls.
    menu.use_classic_frame(interface.campaign_texture("Art/Advisors/domestic.pcx", Rect2(46, 307, 954, 425)),
        Vector2(18, 18))
    var overview := BoxContainer.new()
    overview.name = "DomesticOverview"
    overview.add_theme_constant_override("separation", 12)
    add_child(overview)
    var accounts := HBoxContainer.new()
    accounts.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    accounts.size_flags_stretch_ratio = 1.35
    accounts.add_theme_constant_override("separation", 8)
    overview.add_child(accounts)
    income = add_account(accounts, Color("#e5ebbc"), "Income", INCOME)
    expenses = add_account(accounts, Color("#f0d7b4"), "Expenses", EXPENSES)
    var controls := VBoxContainer.new()
    controls.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    controls.add_theme_constant_override("separation", 8)
    overview.add_child(controls)
    ledger = menu.label("", 16)
    ledger.name = "DomesticTreasury"
    controls.add_child(ledger)
    add_spending(controls, "Science", "science", "science")
    add_spending(controls, "Luxury", "luxury", "luxury")
    research = menu.label("", 14)
    research.name = "DomesticResearch"
    controls.add_child(research)
    feedback = menu.label("", 14)
    feedback.name = "DomesticFeedback"
    controls.add_child(feedback)
    var fit_overview := func():
        var compact := overview.size.x < SIDE_BY_SIDE_MIN_WIDTH
        if overview.vertical != compact:
            overview.vertical = compact
            overview.move_child(controls, 0 if compact else 1)
    overview.resized.connect(fit_overview, Object.CONNECT_DEFERRED)
    fit_overview.call_deferred()
    var cities_title: Label = menu.label("Cities", 17)
    add_child(cities_title)
    var city_scroll := ScrollContainer.new()
    city_scroll.name = "DomesticCitiesScroll"
    city_scroll.vertical_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
    add_child(city_scroll)
    table = GridContainer.new()
    table.name = "DomesticCityTable"
    table.columns = COLUMNS.size()
    table.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    table.add_theme_constant_override("h_separation", 4)
    table.add_theme_constant_override("v_separation", 6)
    city_scroll.add_child(table)
    government = menu.action(menu.footer, "", show_government_dialog)
    government.name = "DomesticGovernment"
    government.add_theme_color_override("font_disabled_color", Color("#675440"))
    var close: Button = menu.action(menu.footer, "Close", interface.hide)
    close.size_flags_horizontal = Control.SIZE_SHRINK_END
    close.custom_minimum_size.x = 78
    var escape := InputEventAction.new()
    escape.action = &"ui_cancel"
    close.shortcut = Shortcut.new()
    close.shortcut.events = [escape]
    refresh(data)
    if open_government and data.editable and data.transition and int(data.anarchy_left) == 0:
        show_government_dialog.call_deferred()


func add_account(parent: Container, tone: Color, title: String, labels: Array) -> Array[Label]:
    var card := PanelContainer.new()
    card.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    var style := StyleBoxFlat.new()
    style.bg_color = tone
    style.set_border_width_all(1)
    style.set_content_margin_all(9)
    style.border_color = Color("#ae8f62")
    card.add_theme_stylebox_override("panel", style)
    parent.add_child(card)
    var rows := GridContainer.new()
    rows.columns = 2
    card.add_child(rows)
    var amounts: Array[Label] = []
    for caption in [title] + labels:
        var name_label: Label = menu.label(caption, 13)
        name_label.size_flags_horizontal = Control.SIZE_EXPAND_FILL
        rows.add_child(name_label)
        var value: Label = menu.label("", 13)
        value.autowrap_mode = TextServer.AUTOWRAP_OFF
        value.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
        value.vertical_alignment = VERTICAL_ALIGNMENT_TOP
        rows.add_child(value)
        amounts.append(value)
    return amounts


func add_spending(parent: Container, caption: String, key: String, icon: String) -> void:
    var row := HBoxContainer.new()
    parent.add_child(row)
    var name_label: Label = menu.label(caption, 14)
    name_label.autowrap_mode = TextServer.AUTOWRAP_OFF
    name_label.custom_minimum_size.x = 68
    row.add_child(name_label)
    var decrease: Button = menu.action(row, "−", change_spending.bind(key, -1))
    decrease.name = "Less" + caption
    style_step(decrease, "minus", "Decrease " + caption.to_lower() + " by 10%")
    var slider := HSlider.new()
    slider.name = caption + "Rate"
    slider.max_value = 10
    slider.step = 1
    slider.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    slider.size_flags_vertical = Control.SIZE_SHRINK_CENTER
    var art := icon_texture(icon)
    if art != null:
        slider.add_theme_icon_override("grabber", art)
        slider.add_theme_icon_override("grabber_highlight", art)
    row.add_child(slider)
    slider.value_changed.connect(func(value: float): set_spending(key, int(value)))
    rates[key] = slider
    var increase: Button = menu.action(row, "+", change_spending.bind(key, 1))
    increase.name = "More" + caption
    style_step(increase, "plus", "Increase " + caption.to_lower() + " by 10%")
    var percentage: Label = menu.label("", 14)
    percentage.autowrap_mode = TextServer.AUTOWRAP_OFF
    percentage.custom_minimum_size.x = 48
    percentage.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
    row.add_child(percentage)
    rate_labels[key] = percentage


func style_step(button: Button, key: String, hint: String) -> void:
    button.size_flags_horizontal = Control.SIZE_SHRINK_CENTER
    button.custom_minimum_size = Vector2(34, 30)
    button.tooltip_text = hint
    var art := icon_texture(key)
    if art != null:
        button.text = ""
        button.icon = art
        button.icon_alignment = HORIZONTAL_ALIGNMENT_CENTER
        button.add_theme_constant_override("icon_max_width", 18)
    rate_buttons.append(button)


func icon_texture(key: String) -> Texture2D:
    var spec: Dictionary = interface.shell.hud_art.get("icons", {}).get(key, {})
    if spec.is_empty():
        return null
    var crop: Array = spec.get("crop_region", [0, 0, 0, 0])
    return interface.campaign_texture(spec.path, Rect2(crop[0], crop[1], crop[2], crop[3]), spec.get("shadows", true))


func texture_view(art: Texture2D, extent: Vector2) -> TextureRect:
    var view := TextureRect.new()
    view.texture = art
    view.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
    view.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
    view.custom_minimum_size = extent
    view.size = extent
    return view


func refresh(data: Dictionary, message := "") -> void:
    if data.has("error"):
        feedback.text = str(data.error)
        feedback.show()
        return
    current = data
    update_account(income, int(data.income), data.income_rows)
    update_account(expenses, int(data.expenses), data.expense_rows)
    ledger.text = "Treasury %d gold\nNet %+d per turn · Taxes %d%%" % [
        int(data.treasury), int(data.net), int(data.tax) * 10]
    for key in rates:
        rates[key].set_value_no_signal(data[key])
        rates[key].editable = data.editable
        rate_labels[key].text = "%d%%" % (int(data[key]) * 10)
        interface.shell.get_node("CanvasLayer/AdvisorPanel/" + str(key).capitalize() + "Rate").set_value_no_signal(data[key])
    for button in rate_buttons:
        button.disabled = not data.editable
    research.text = "Research  %s" % data.research
    government.text = "Government  ·  " + str(data.government)
    government.disabled = not data.editable or (not data.transition and data.governments.size() < 2)
    if message.is_empty() and data.transition:
        message = "Choose a government" if int(data.anarchy_left) == 0 else "%d turns of anarchy remain" % int(data.anarchy_left)
    feedback.text = message
    feedback.visible = not message.is_empty()
    refresh_cities()


func update_account(labels: Array[Label], total: int, values: Array) -> void:
    labels[0].text = str(total)
    for index in values.size():
        labels[index + 1].text = str(int(values[index]))


func refresh_cities() -> void:
    for old in table.get_children():
        table.remove_child(old)
        old.queue_free()
    for column in COLUMNS:
        var heading := HBoxContainer.new()
        heading.alignment = BoxContainer.ALIGNMENT_CENTER
        heading.custom_minimum_size = Vector2(column[2], 23)
        heading.tooltip_text = column[0]
        heading.mouse_filter = Control.MOUSE_FILTER_PASS
        table.add_child(heading)
        var icon := icon_texture(column[1])
        if icon != null:
            var view := texture_view(icon, Vector2(20, 20))
            view.mouse_filter = Control.MOUSE_FILTER_IGNORE
            heading.add_child(view)
        else:
            var label: Label = menu.label(column[0], 12)
            label.autowrap_mode = TextServer.AUTOWRAP_OFF
            heading.add_child(label)
    for city in current.cities:
        var button: Button = menu.action(table, city.name, interface.shell.open_domestic_city.bind(int(city.id)))
        button.name = "DomesticCity_%d" % int(city.id)
        button.tooltip_text = city.name
        button.disabled = not current.editable
        add_cell(pair(city.food), 1)
        add_cell(pair(city.shields), 2)
        add_cell(pair(city.commerce), 3)
        add_cell(str(int(city.maintenance)), 4)
        add_cell(pair(city.mood), 5)
        add_cell(str(int(city.science)), 6)
        add_cell(str(int(city.tax)), 7)
        add_portraits(city.residents)
        add_cell(city.production, 9)


func pair(values: Array) -> String:
    return "%d · %d" % [int(values[0]), int(values[1])]


func add_cell(value: String, column: int) -> void:
    var label: Label = menu.label(value, 12)
    label.custom_minimum_size.x = COLUMNS[column][2]
    label.autowrap_mode = TextServer.AUTOWRAP_OFF
    label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    label.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
    label.clip_text = true
    label.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    label.tooltip_text = "%s\n%s" % [COLUMNS[column][0], value]
    label.mouse_filter = Control.MOUSE_FILTER_PASS
    table.add_child(label)


func add_portraits(residents: Array) -> void:
    var cell := Control.new()
    cell.custom_minimum_size = Vector2(76, 30)
    table.add_child(cell)
    var ordered := residents.duplicate()
    ordered.sort_custom(func(a: Array, b: Array):
        return (int(a[1]) if a[2] else 3) < (int(b[1]) if b[2] else 3))
    var names: PackedStringArray = []
    var width := minf(26.0, 76.0 / maxf(1, ordered.size()))
    var x := (76.0 - width * ordered.size()) * 0.5
    for resident in ordered:
        var kind: String = ["Happy", "Content", "Unhappy"][int(resident[1])] if resident[2] else str(resident[3])
        names.append(kind)
        var art: Texture2D = interface.citizen_texture(int(current.era), int(resident[0]), int(resident[1]), resident[2])
        if art != null:
            var view := texture_view(art, Vector2(width, 26))
            view.mouse_filter = Control.MOUSE_FILTER_IGNORE
            view.position = Vector2(x, 3)
            cell.add_child(view)
        x += width
    cell.tooltip_text = ", ".join(names)


func change_spending(key: String, step: int) -> void:
    set_spending(key, clampi(int(current[key]) + step, 0, 10))


func set_spending(key: String, value: int) -> void:
    if not current.editable or int(current[key]) == value:
        return
    var message: String = interface.shell.domestic_command("domestic-spending %d %d %d %s %d" %
        [int(current.turn), int(current.science), int(current.luxury), key, value])
    refresh(interface.shell.domestic_data(), message if " error:" in message else "")


func show_government_dialog() -> void:
    if not current.editable:
        return
    if current.transition and int(current.anarchy_left) > 0:
        return
    var dialog := ConfirmationDialog.new()
    dialog.name = "DomesticGovernmentChoice" if current.transition else "DomesticRevolution"
    dialog.title = "Choose Government" if current.transition else "Start a Revolution"
    var turn: int = current.turn
    if current.transition:
        var choices := OptionButton.new()
        choices.name = "GovernmentChoices"
        dialog.add_child(choices)
        for option in current.governments:
            choices.add_item(option[1], int(option[0]))
        dialog.confirmed.connect(func(): choose_government(turn, choices.get_selected_id()))
    else:
        dialog.dialog_text = "Start a revolution? Your civilization will enter anarchy before choosing a new government."
        dialog.confirmed.connect(func(): choose_government(turn))
    add_child(dialog)
    dialog.confirmed.connect(dialog.queue_free)
    dialog.canceled.connect(dialog.queue_free)
    dialog.popup_centered(Vector2i(mini(460, int(interface.size.x) - 48), 0))


func choose_government(turn: int, government_id := -1) -> void:
    var command := "domestic-revolution %d" % turn if government_id < 0 else "domestic-government %d %d" % [turn, government_id]
    var message: String = interface.shell.domestic_command(command)
    refresh(interface.shell.domestic_data(), message)
    if government_id >= 0 and not current.transition and not " error:" in message:
        interface.shell.prompt_pending_research.call_deferred()
