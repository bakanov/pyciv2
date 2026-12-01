extends Control

var shell: Node
var atlas: Object


func _ready() -> void:
    atlas = ClassDB.instantiate("SpriteAtlas")
    mouse_filter = Control.MOUSE_FILTER_IGNORE


func classic(path: String, crop := Rect2()) -> Texture2D:
    return atlas.call("load_classic", path, crop, true, false)


func clear_panel() -> void:
    for child in get_children():
        remove_child(child)
        child.queue_free()
    visible = true


func rect(x: float, y: float, width: float, height: float) -> Rect2:
    return Rect2(64 + x, y, width, height)


func background(path: String, shadows := true) -> void:
    clear_panel()
    var image = TextureRect.new()
    image.texture = atlas.call("load_classic", path, Rect2(), shadows, false)
    image.position = Vector2(64, 0)
    image.size = Vector2(1024, 768)
    image.mouse_filter = Control.MOUSE_FILTER_IGNORE
    add_child(image)


func text(value: String, area: Rect2, color := Color.BLACK, font_size := 14) -> Label:
    var label = Label.new()
    label.text = value
    label.position = area.position
    label.size = area.size
    label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    label.add_theme_color_override("font_color", color)
    label.add_theme_font_size_override("font_size", font_size)
    add_child(label)
    return label


func style_control(control: Control) -> void:
    var style = StyleBoxFlat.new()
    style.bg_color = Color(0.78, 0.74, 0.63, 0.96)
    style.border_color = Color(0.30, 0.28, 0.22, 1.0)
    style.set_border_width_all(1)
    control.add_theme_stylebox_override("normal", style)
    control.add_theme_color_override("font_color", Color.BLACK)


func button(value: String, area: Rect2, action: Callable) -> Button:
    var control = Button.new()
    control.text = value
    control.position = area.position
    control.size = area.size
    control.add_theme_font_size_override("font_size", 13)
    style_control(control)
    add_child(control)
    control.pressed.connect(action)
    return control


func close_button() -> void:
    button("Close", rect(900, 720, 100, 36), func(): visible = false)


func panel(area: Rect2, color: Color) -> void:
    var rectangle = ColorRect.new()
    rectangle.position = area.position
    rectangle.size = area.size
    rectangle.color = color
    rectangle.mouse_filter = Control.MOUSE_FILTER_IGNORE
    add_child(rectangle)


func title(value: String, color := Color.BLACK) -> void:
    var label = text(value, rect(250, 12, 540, 45), color, 25)
    label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER


func portrait(kind: String, era: int = 0) -> void:
    var image = TextureRect.new()
    image.texture = classic("Art/SmallHeads/popup" + kind + ".pcx", Rect2(0, (era + 1) * 150 - 110, 149, 110))
    image.position = Vector2(64 + 851, 0)
    image.size = Vector2(149, 110)
    image.mouse_filter = Control.MOUSE_FILTER_IGNORE
    add_child(image)


func leader(race: String, era: int = 0) -> void:
    if race.is_empty():
        return
    var image = TextureRect.new()
    image.texture = atlas.call("load_leader", race, era)
    image.position = Vector2(64 + 414, 81)
    image.size = Vector2(196, 196)
    image.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
    image.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
    image.mouse_filter = Control.MOUSE_FILTER_IGNORE
    add_child(image)


func copy_options(source: OptionButton, area: Rect2) -> OptionButton:
    var options = OptionButton.new()
    options.position = area.position
    options.size = area.size
    style_control(options)
    for index in range(source.item_count):
        options.add_item(source.get_item_text(index), source.get_item_id(index))
        options.set_item_metadata(index, source.get_item_metadata(index))
    if source.item_count > 0 and source.selected >= 0:
        options.select(source.selected)
    options.item_selected.connect(func(index): source.select(index))
    add_child(options)
    return options


func show_report(heading: String, body: String) -> void:
    background("Art/Advisors/foreign.pcx")
    title(heading.to_upper())
    portrait("FOREIGN")
    text(body, rect(65, 155, 650, 490), Color.BLACK, 15)
    close_button()


func texture(path: String, area: Rect2, crop := Rect2()) -> TextureRect:
    return image_texture(classic(path, crop), area)


func image_texture(value: Texture2D, area: Rect2) -> TextureRect:
    var image = TextureRect.new()
    image.texture = value
    image.position = area.position
    image.size = area.size
    image.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
    image.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
    image.mouse_filter = Control.MOUSE_FILTER_IGNORE
    add_child(image)
    return image


func city_icon(crop: Rect2, area: Rect2) -> TextureRect:
    return texture("Art/city screen/CityIcons.pcx", area, crop)


func unit_icon(icon: int, area: Rect2) -> TextureRect:
    var crop = Rect2(1 + icon % 14 * 33, 1 + icon / 14 * 33, 32, 32)
    return texture("Art/Units/units_32.pcx", area, crop)


func building_icon(icon: int, area: Rect2) -> TextureRect:
    return texture("Art/city screen/buildings-small.pcx", area, Rect2(33, 33 + icon * 33, 32, 32))


func resource_icon(icon: int, area: Rect2) -> TextureRect:
    return texture("Art/resources.pcx", area, Rect2(icon % 6 * 50, icon / 6 * 50, 50, 50))


func centered_text(value: String, area: Rect2, font_size := 14) -> void:
    var label = text(value, area, Color.BLACK, font_size)
    label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER


func number(value: Variant) -> String:
    return str(int(value))


func browse_city(direction: int) -> void:
    var cities = shell.get_node("CanvasLayer/AdvisorPanel/CitySelector")
    if cities.item_count == 0:
        return
    var current = max(0, cities.selected)
    shell.select_production_city((current + direction + cities.item_count) % cities.item_count)


func city_resident(resident: Dictionary, index: int, era: int, area: Rect2) -> void:
    var crop: Rect2
    if resident.default:
        var mood_rows = [0, 1, 3]
        var row = mood_rows[clampi(int(resident.mood), 0, 2)]
        crop = Rect2(1, 1 + (4 * era + row) * 50, 48, 48)
    else:
        crop = Rect2(1 + 50 * era, 801 + max(0, int(resident.citizen_type) - 1) * 50, 48, 48)
    var head = texture("Art/SmallHeads/popHeads.pcx", area, crop)
    head.mouse_filter = Control.MOUSE_FILTER_STOP
    head.tooltip_text = str(resident.name) + " — click to manage this citizen"
    head.gui_input.connect(func(event):
        if event is InputEventMouseButton and event.pressed and event.button_index == MOUSE_BUTTON_LEFT:
            shell.selected_resident = index
            shell.show_production()
    )


func yield_icons(counts: Array, crops: Array, area: Rect2) -> void:
    var total = 0
    for count in counts:
        total += max(0, int(count))
    if total == 0:
        return
    var spacer = 100.0 if counts.size() > 1 and int(counts[0]) > 0 else 0.0
    var step = min(22.0, (area.size.x - spacer) / total)
    var x = area.position.x
    for item in range(mini(int(counts[0]), 80)):
        city_icon(crops[0], Rect2(x, area.position.y, 22, area.size.y))
        x += step
    if counts.size() == 1:
        return
    x = area.end.x - 22.0
    for group in range(1, counts.size()):
        for item in range(mini(int(counts[group]), 80)):
            city_icon(crops[group], Rect2(x, area.position.y, 22, area.size.y))
            x -= step


func storage_icons(stored: int, total: int, full: Rect2, empty: Rect2, area: Rect2) -> void:
    if total <= 0:
        return
    var columns = max(1, int(ceil(sqrt(total))))
    var rows = max(1, int(ceil(float(total) / columns)))
    var size = min(area.size.x / columns, area.size.y / rows)
    for index in range(total):
        var point = area.position + Vector2(index % columns * size, index / columns * size)
        city_icon(full if index < stored else empty, Rect2(point, Vector2(size, size)))


func city_production_icon(production: Dictionary, area: Rect2, owner: int) -> void:
    if production.kind == "unit":
        var frame = atlas.call("load_unit", str(production.art))
        if frame is Dictionary and frame.has("base"):
            image_texture(frame.base, area)
            var clothing = image_texture(frame.clothing, area)
            var palette = atlas.call("load_classic", "Art/Units/Palettes/ntp%02d.pcx" % owner,
                Rect2(0, 0, 1, 1), false, false)
            if palette is Texture2D:
                clothing.modulate = palette.get_image().get_pixel(0, 0)
        else:
            unit_icon(int(production.icon), area)
    elif production.kind == "building":
        building_icon(int(production.icon), area)
    elif production.kind == "wealth":
        city_icon(Rect2(64, 2, 29, 29), area)


func production_choice_icon(choice: Dictionary) -> Texture2D:
    if choice.kind == "unit":
        var icon = int(choice.icon)
        return classic("Art/Units/units_32.pcx", Rect2(1 + icon % 14 * 33, 1 + icon / 14 * 33, 32, 32))
    if choice.kind == "building":
        return classic("Art/city screen/buildings-small.pcx", Rect2(33, 33 + int(choice.icon) * 33, 32, 32))
    return classic("Art/city screen/CityIcons.pcx", Rect2(64, 2, 29, 29))


func choose_production(index: int) -> void:
    var options = shell.get_node("CanvasLayer/AdvisorPanel/ProductionOptions")
    if index < 0 or index >= options.item_count:
        return
    options.select(index)
    shell.apply_production()


func close_production_menu() -> void:
    var menu = get_node_or_null("ProductionMenu")
    if menu != null:
        remove_child(menu)
        menu.queue_free()


func show_production_menu(data: Dictionary) -> void:
    if get_node_or_null("ProductionMenu") != null:
        close_production_menu()
        return
    var menu = Panel.new()
    menu.name = "ProductionMenu"
    menu.position = rect(690, 115, 320, 380).position
    menu.size = Vector2(320, 380)
    menu.mouse_filter = Control.MOUSE_FILTER_STOP
    add_child(menu)
    var background_image = TextureRect.new()
    background_image.texture = classic("Art/city screen/ProductionQueueBox.pcx")
    background_image.size = menu.size
    background_image.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
    background_image.stretch_mode = TextureRect.STRETCH_SCALE
    background_image.mouse_filter = Control.MOUSE_FILTER_IGNORE
    menu.add_child(background_image)
    var heading = Label.new()
    heading.text = "Choose production"
    heading.position = Vector2(14, 7)
    heading.size = Vector2(230, 28)
    heading.add_theme_color_override("font_color", Color.BLACK)
    heading.add_theme_font_size_override("font_size", 15)
    menu.add_child(heading)
    var close = Button.new()
    close.text = "X"
    close.position = Vector2(278, 6)
    close.size = Vector2(32, 28)
    style_control(close)
    menu.add_child(close)
    close.pressed.connect(close_production_menu)
    var scroll = ScrollContainer.new()
    scroll.name = "Choices"
    scroll.position = Vector2(10, 40)
    scroll.size = Vector2(300, 328)
    menu.add_child(scroll)
    var rows = VBoxContainer.new()
    rows.name = "Rows"
    rows.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    rows.add_theme_constant_override("separation", 4)
    scroll.add_child(rows)
    for index in range(data.production_choices.size()):
        var choice = data.production_choices[index]
        var row = Button.new()
        row.text = str(choice.name) + "\n" + str(choice.turns)
        row.icon = production_choice_icon(choice)
        row.alignment = HORIZONTAL_ALIGNMENT_LEFT
        row.action_mode = BaseButton.ACTION_MODE_BUTTON_PRESS
        row.custom_minimum_size = Vector2(286, 54)
        row.add_theme_font_size_override("font_size", 12)
        row.add_theme_color_override("font_color", Color.BLACK)
        row.tooltip_text = str(choice.details)
        style_control(row)
        rows.add_child(row)
        row.pressed.connect(func(): choose_production(index))


func close_city() -> void:
    visible = false
    shell.get_node("CanvasLayer/GameHUD").visible = true


func show_city() -> void:
    background("Art/city screen/background.pcx", false)
    shell.get_node("CanvasLayer/GameHUD").visible = false
    shell.advisor_panel.visible = false
    var data = JSON.parse_string(shell.game.city_interface(shell.selected_city))
    if not data is Dictionary:
        text("City information is unavailable.", rect(250, 300, 500, 80), Color.WHITE, 18)
        close_button()
        return
    var city_map_data = shell.game.city_map_data(shell.selected_city)
    if city_map_data.size() == 2:
        var map_frame = Control.new()
        map_frame.position = rect(0, 90, 1024, 419).position
        map_frame.size = Vector2(1024, 419)
        map_frame.clip_contents = true
        map_frame.mouse_filter = Control.MOUSE_FILTER_IGNORE
        add_child(map_frame)
        var city_map = ClassDB.instantiate("PythonMapView")
        map_frame.add_child(city_map)
        city_map.position = Vector2.ZERO
        city_map.set_view_size(1024.0, 419.0)
        city_map.set_render_data(city_map_data[0], city_map_data[1])
        city_map.set_process_input(false)

    centered_text(str(data.name), rect(302, 2, 406, 34), 24)
    centered_text(number(data.gold) + " GOLD     " + str(data.government).to_upper(), rect(302, 39, 406, 24), 13)
    centered_text("POP " + number(data.population) + "     " + str(data.date), rect(302, 61, 406, 24), 13)
    button("<", rect(306, 17, 54, 58), func(): browse_city(-1))
    button(">", rect(650, 17, 54, 58), func(): browse_city(1))
    button("X", rect(944, 8, 58, 58), close_city)
    text("CULTURE  " + number(data.culture_per_turn) + " per turn", rect(716, 3, 215, 26), Color.BLACK, 13)
    text("Total: " + number(data.culture) + "/" + number(data.culture_target), rect(718, 58, 180, 22), Color.BLACK, 12)
    text("STRATEGIC RESOURCES", rect(8, 3, 245, 22), Color.BLACK, 12)
    var strategic = 0
    var luxuries = 0
    for resource in data.resources:
        if int(resource.kind) == 2:
            resource_icon(int(resource.icon), rect(10 + strategic * 52, 28, 40, 40))
            centered_text(number(resource.count), rect(10 + strategic * 52, 66, 40, 18), 12)
            strategic += 1
        elif int(resource.kind) == 1:
            var y = 538 + luxuries * 34
            text("(" + number(resource.count) + ")", rect(161, y, 30, 28), Color.BLACK, 12)
            resource_icon(int(resource.icon), rect(192, y, 28, 28))
            text(str(resource.name), rect(221, y + 3, 58, 25), Color.BLACK, 10)
            luxuries += 1

    var residents = data.residents
    var spacing = min(48.0, 960.0 / max(1, residents.size()))
    var start = 512.0 - (residents.size() - 1) * spacing / 2.0
    var era = clampi(int(data.era), 0, 3)
    for index in range(residents.size()):
        city_resident(residents[index], index, era, rect(start + index * spacing, 433, 48, 48))

    text("IMPROVEMENTS", rect(8, 511, 140, 22), Color.BLACK, 11)
    var row = 0
    for building in data.buildings:
        var y = 536 + row * 28
        building_icon(int(building.icon), rect(8, y, 26, 26))
        text(str(building.name), rect(36, y + 2, 112, 25), Color.BLACK, 11)
        row += 1
    text("LUXURIES", rect(161, 511, 115, 22), Color.BLACK, 11)
    if luxuries == 0:
        text("None connected", rect(161, 538, 115, 25), Color.BLACK, 11)

    var production = data.production
    text("PRODUCTION  " + number(production.gross) + " per turn", rect(290, 510, 250, 24), Color.BLACK, 12)
    yield_icons([production.lost, production.useful], [Rect2(160, 5, 22, 22), Rect2(129, 5, 22, 22)],
        rect(460, 524, 400, 22))
    if production.cost != null:
        storage_icons(int(production.stored), int(production.cost), Rect2(129, 5, 22, 22),
            Rect2(253, 5, 22, 22), rect(790, 585, 100, 80))
    var food = data.food
    text("FOOD  " + number(food.produced) + " per turn", rect(290, 554, 250, 24), Color.BLACK, 12)
    yield_icons([food.consumed, max(0, int(food.surplus))], [Rect2(223, 7, 20, 20), Rect2(191, 7, 20, 20)],
        rect(290, 571, 488, 22))
    storage_icons(int(food.stored), int(food.box), Rect2(191, 7, 20, 20), Rect2(284, 7, 20, 20),
        rect(790, 670, 100, 80))
    var growth = "Not growing" if food.turns == null else ("Starving" if int(food.turns) < 0 else "Growth in " + number(food.turns) + " turns")
    text(growth, rect(790, 558, 115, 25), Color.BLACK, 11)

    var commerce = data.commerce
    text("COMMERCE", rect(290, 611, 180, 23), Color.BLACK, 12)
    city_icon(Rect2(95, 2, 30, 30), rect(290, 627, 25, 25))
    yield_icons([commerce.taxes], [Rect2(64, 2, 29, 29)], rect(490, 627, 185, 25))
    text(number(commerce.taxes) + " gold (" + str(10 - int(commerce.science_rate) - int(commerce.luxury_rate)) + "0%)",
        rect(685, 629, 100, 23), Color.BLACK, 11)
    city_icon(Rect2(34, 2, 29, 29), rect(685, 658, 25, 25))
    yield_icons([commerce.beakers], [Rect2(64, 2, 29, 29)], rect(490, 658, 185, 25))
    text(number(commerce.beakers) + " (" + str(commerce.science_rate) + "0%)", rect(718, 660, 67, 23), Color.BLACK, 11)
    city_icon(Rect2(373, 2, 29, 29), rect(290, 690, 24, 24))
    yield_icons([commerce.happiness], [Rect2(64, 2, 29, 29)], rect(490, 690, 185, 25))
    text(number(commerce.happiness) + " (" + str(commerce.luxury_rate) + "0%)", rect(718, 692, 67, 23), Color.BLACK, 11)
    text("Corruption: " + number(commerce.corrupted), rect(320, 629, 160, 23), Color.BLACK, 11)

    var production_button = TextureButton.new()
    production_button.position = rect(906, 515, 114, 95).position
    production_button.size = Vector2(114, 95)
    production_button.ignore_texture_size = true
    production_button.action_mode = BaseButton.ACTION_MODE_BUTTON_PRESS
    production_button.stretch_mode = TextureButton.STRETCH_KEEP_ASPECT_CENTERED
    production_button.texture_normal = classic("Art/city screen/ProdButton.pcx", Rect2(1, 0, 114, 95))
    production_button.texture_hover = classic("Art/city screen/ProdButton.pcx", Rect2(116, 0, 115, 95))
    production_button.texture_pressed = classic("Art/city screen/ProdButton.pcx", Rect2(231, 0, 115, 95))
    production_button.tooltip_text = "Choose another unit or building"
    add_child(production_button)
    production_button.pressed.connect(func(): show_production_menu(data))
    city_production_icon(production, rect(913, 519, 88, 80), int(data.owner))
    centered_text(str(production.name), rect(902, 607, 110, 36), 12)
    var complete = "Converts to gold" if production.kind == "wealth" else "No completion"
    if production.turns != null:
        complete = "Complete in " + number(production.turns) + " turns"
    centered_text(complete, rect(902, 643, 110, 35), 10)
    centered_text("Click picture to change", rect(902, 684, 112, 25), 10)
    var hurry = button("Hurry", rect(902, 737, 112, 25), shell.hurry_production)
    hurry.disabled = production.cost == null

    var resident_options = copy_options(shell.get_node("CanvasLayer/AdvisorPanel/ResidentOptions"), rect(8, 687, 132, 28))
    resident_options.item_selected.connect(shell.select_resident)
    copy_options(shell.get_node("CanvasLayer/AdvisorPanel/CitizenOptions"), rect(142, 687, 137, 28))
    button("Assign citizen", rect(8, 721, 271, 28), shell.apply_citizen)
    text("GARRISON", rect(290, 719, 85, 22), Color.BLACK, 10)
    for index in range(data.garrison.size()):
        var unit = data.garrison[index]
        var icon = unit_icon(int(unit.icon), rect(375 + index * 35, 718, 32, 32))
        icon.tooltip_text = str(unit.name) + "  HP " + number(unit.hp) + "/" + number(unit.max_hp) + "  Moves " + str(unit.movement)


func show_domestic() -> void:
    background("Art/Advisors/domestic.pcx")
    title("Domestic Advisor")
    portrait("DOMESTIC")
    panel(rect(75, 75, 300, 112), Color(0.48, 0.78, 0.38, 0.72))
    panel(rect(375, 75, 165, 112), Color(0.86, 0.52, 0.36, 0.72))
    text(shell.game.command("economy"), rect(83, 82, 445, 155), Color.BLACK, 13)
    var science_value = shell.get_node("CanvasLayer/AdvisorPanel/ScienceRate").value
    var luxury_value = shell.get_node("CanvasLayer/AdvisorPanel/LuxuryRate").value
    text("Science " + str(int(science_value * 10)) + "%", rect(545, 85, 180, 26), Color.BLACK, 14)
    var science = HSlider.new()
    science.position = rect(545, 112, 220, 24).position
    science.size = Vector2(220, 24)
    science.min_value = 0
    science.max_value = 10
    science.step = 1
    science.value = science_value
    add_child(science)
    science.value_changed.connect(func(value):
        shell.get_node("CanvasLayer/AdvisorPanel/ScienceRate").value = value
        shell.apply_economy()
    )
    text("Luxury " + str(int(luxury_value * 10)) + "%", rect(545, 142, 180, 26), Color.BLACK, 14)
    var luxury = HSlider.new()
    luxury.position = rect(545, 169, 220, 24).position
    luxury.size = Vector2(220, 24)
    luxury.min_value = 0
    luxury.max_value = 10
    luxury.step = 1
    luxury.value = luxury_value
    add_child(luxury)
    luxury.value_changed.connect(func(value):
        shell.get_node("CanvasLayer/AdvisorPanel/LuxuryRate").value = value
        shell.apply_economy()
    )
    text(shell.game.command("cities"), rect(75, 280, 850, 390), Color.BLACK, 14)
    close_button()


func show_science() -> void:
    background("Art/Advisors/science_ancient.pcx")
    title("Science Advisor")
    portrait("SCIENCE")
    text(shell.game.command("research"), rect(55, 90, 700, 210), Color.BLACK, 15)
    copy_options(shell.get_node("CanvasLayer/AdvisorPanel/ResearchOptions"), rect(55, 320, 500, 38))
    button("Research", rect(55, 370, 180, 36), shell.apply_research)
    text("Choose a technology to research.", rect(55, 420, 700, 90), Color.BLACK, 14)
    close_button()


func contact_civilization() -> String:
    var options = shell.get_node("CanvasLayer/AdvisorPanel/ContactOptions")
    if options.selected < 0:
        return ""
    return str(options.get_item_metadata(options.selected))


func show_diplomacy() -> void:
    background("Art/Diplomacy/talk_offer.pcx")
    var civilization = contact_civilization()
    title("Diplomacy", Color.WHITE)
    if not civilization.is_empty():
        leader(shell.game.civilization_pedia(civilization))
    text(shell.advisor_report.text, rect(300, 325, 440, 120), Color.BLACK, 14)
    var contacts = copy_options(shell.get_node("CanvasLayer/AdvisorPanel/ContactOptions"), rect(300, 450, 440, 36))
    contacts.item_selected.connect(func(_index):
        shell.show_diplomacy()
    )
    button("Negotiate Trade", rect(300, 500, 210, 36), show_negotiation)
    button("Declare War", rect(300, 545, 210, 36), shell.declare_war)
    button("Sign Peace", rect(520, 500, 210, 36), shell.sign_peace)
    button("Right of Passage", rect(520, 545, 210, 36), shell.grant_passage)
    button("Close", rect(410, 610, 210, 36), func(): visible = false)


func show_negotiation() -> void:
    background("Art/Diplomacy/counter.pcx")
    var civilization = contact_civilization()
    title("Trade with " + civilization, Color.WHITE)
    if not civilization.is_empty():
        leader(shell.game.civilization_pedia(civilization))
    text(shell.game.command("contacts"), rect(300, 325, 440, 105), Color.BLACK, 14)
    var passage = CheckBox.new()
    passage.text = "Mutual right of passage"
    passage.position = rect(310, 440, 420, 34).position
    passage.size = Vector2(420, 34)
    passage.add_theme_color_override("font_color", Color.BLACK)
    add_child(passage)
    passage.toggled.connect(func(_enabled): shell.grant_passage())
    button("Sign Peace", rect(300, 500, 200, 36), shell.sign_peace)
    button("Declare War", rect(520, 500, 200, 36), shell.declare_war)
    button("Close", rect(410, 590, 200, 36), show_diplomacy)


func show_trade_offer() -> void:
    show_diplomacy()
    button("Accept Offer", rect(300, 630, 200, 34), func(): shell.respond_to_trade("accept"))
    button("Decline Offer", rect(520, 630, 200, 34), func(): shell.respond_to_trade("decline"))
