extends RefCounted

const MAP_SIZE := Vector2(1024, 419)
const FOOD_ICONS: Array[Rect2] = [Rect2(284, 7, 20, 20), Rect2(191, 7, 20, 20), Rect2(315, 7, 20, 20)]
const SHIELD_ICONS: Array[Rect2] = [Rect2(253, 5, 22, 22), Rect2(129, 5, 22, 22), Rect2(160, 5, 22, 22)]
const CITY_NAVIGATION := "Art/city screen/cityMgmtButtons.pcx"
const CITIZEN_MOODS := ["Happy", "Content", "Unhappy"]
const SPECIALIST_EFFECTS := [
    ["Luxury", "effect_smiley_face"],
    ["Gold", "effect_good_gold"],
    ["Science", "effect_beaker"],
    ["Corruption", "effect_wasted_gold"],
    ["Construction", "effect_shield"],
]

var menu: CenterContainer
var interface: Control
var shell: Node


func build(data: Dictionary) -> void:
    menu.footer.hide()
    var header: HBoxContainer = menu.header
    var prev := art_button(header, "Previous city", CITY_NAVIGATION, 1, 48, interface.browse_city.bind(-1))
    header.move_child(prev, 0)
    art_button(header, "Next city", CITY_NAVIGATION, 42, 48, interface.browse_city.bind(1))
    art_button(header, "Close city", CITY_NAVIGATION, 155, 38, interface.close_city)

    var population := str(int(data.population))
    var limit: Variant = data.food.get("village_limit")
    if limit != null: population += " / %d" % int(limit)
    var summary: Label = menu.label("%s  •  Population %s  •  %s  •  %d gold  •  Culture %d / %d (%+d)" % [
        data.date, population, data.government, int(data.gold),
        int(data.culture), int(data.culture_target), int(data.culture_per_turn)], 13)
    summary.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
    menu.body.add_child(summary)
    if data.disorder:
        var warning: Label = menu.label("Civil disorder", 15)
        warning.name = "CityDisorder"
        warning.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
        warning.add_theme_color_override("font_color", Color("#8d301c"))
        menu.body.add_child(warning)
    add_terrain(int(data.id))

    var cards := GridContainer.new()
    cards.name = "CityCards"
    cards.add_theme_constant_override("h_separation", 9)
    cards.add_theme_constant_override("v_separation", 9)
    menu.body.add_child(cards)
    var fit := func():
        cards.columns = 4 if menu.size.x >= 970.0 else 2 if menu.size.x >= 490.0 else 1
    fit.call()
    menu.resized.connect(fit)

    add_citizens(card(cards, "Citizens"), data)
    add_economy(card(cards, "Economy & storage"), data)
    add_inventory(card(cards, "City inventory"), data)
    add_production(card(cards, "Current production"), data)


func add_terrain(city_id: int) -> void:
    var view: Array = shell.game.city_map_data(city_id)
    if view.size() != 4:
        menu.body.add_child(menu.label("The city map is unavailable."))
        return
    var terrain := Control.new()
    terrain.name = "CityTerrain"
    terrain.clip_contents = true
    terrain.mouse_filter = Control.MOUSE_FILTER_STOP
    terrain.tooltip_text = "Click a plot to place or remove a worker. Click the center to reassign workers."
    menu.body.add_child(terrain)
    var map = ClassDB.instantiate("PythonMapView")
    map.name = "CityMap"
    terrain.add_child(map)
    map.set_city_view(view[2], view[3])
    map.set_render_data(view[0], view[1])
    map.set_process_input(false)
    map.set_process_unhandled_input(false)
    var fit := func():
        var zoom := maxf(0.01, terrain.size.x / MAP_SIZE.x)
        terrain.custom_minimum_size.y = minf(328.0, MAP_SIZE.y * zoom)
        map.scale = Vector2.ONE * zoom
        map.position.y = (terrain.size.y - MAP_SIZE.y * zoom) / 2.0
    terrain.resized.connect(fit)
    fit.call_deferred()
    terrain.gui_input.connect(func(event: InputEvent):
        if event is InputEventMouseButton and event.pressed and event.button_index == MOUSE_BUTTON_LEFT:
            var point: Vector2 = map.transform.affine_inverse() * event.position
            var tile = map.city_tile_at_screen(point)
            if tile is Vector2i:
                terrain.accept_event()
                shell.work_city_plot(city_id, tile)
    )


func art_button(parent: Container, title: String, path: String, x: int, width: int,
        action: Callable) -> BaseButton:
    var normal: Texture2D = interface.classic(path, Rect2(x, 1, width, 48))
    if normal == null:
        return menu.action(parent, title, action)
    var button := TextureButton.new()
    button.ignore_texture_size = true
    button.stretch_mode = TextureButton.STRETCH_KEEP_ASPECT_CENTERED
    button.custom_minimum_size = Vector2(36, 34)
    button.texture_normal = normal
    button.texture_hover = interface.classic(path, Rect2(x, 50, width, 48))
    button.texture_pressed = interface.classic(path, Rect2(x, 99, width, 48))
    button.tooltip_text = title
    button.pressed.connect(action)
    parent.add_child(button)
    return button


func card(parent: GridContainer, heading: String) -> VBoxContainer:
    var panel := PanelContainer.new()
    panel.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    var style := StyleBoxFlat.new()
    style.bg_color = Color("#f7ecd5")
    style.border_color = Color("#ccb483")
    style.set_border_width_all(1)
    style.set_corner_radius_all(4)
    style.set_content_margin_all(9)
    panel.add_theme_stylebox_override("panel", style)
    parent.add_child(panel)
    var rows := VBoxContainer.new()
    rows.add_theme_constant_override("separation", 6)
    panel.add_child(rows)
    rows.add_child(menu.label(heading, 16))
    return rows


func add_citizens(rows: VBoxContainer, data: Dictionary) -> void:
    var heads := HFlowContainer.new()
    heads.add_theme_constant_override("h_separation", 3)
    heads.add_theme_constant_override("v_separation", 3)
    rows.add_child(heads)
    var era := clampi(int(data.era), 0, 3)
    var specialists := CITIZEN_MOODS.size()
    var groups: Array[Array] = [[], [], [], []]
    for index in data.residents.size():
        var resident: Dictionary = data.residents[index]
        var group := clampi(int(resident.mood), 0, specialists - 1) if resident.default else specialists
        groups[group].append(index)
    for group in groups:
        for index in group:
            var portrait := citizen_portrait(data.residents[index], index, era)
            if index == group[0] and heads.get_child_count() > 0:
                var separator := MarginContainer.new()
                separator.add_theme_constant_override("margin_left", 8)
                heads.add_child(separator)
                separator.add_child(portrait)
            else:
                heads.add_child(portrait)
    var resident_options := city_options(rows, "ResidentOptions", "CityResident")
    resident_options.item_selected.connect(shell.select_resident)
    if resident_options.selected >= 0:
        var resident: Dictionary = data.residents[resident_options.get_selected_id()]
        var assignment := "Working as %s" % resident.name
        if resident.tile is Array:
            assignment = "Working tile %d, %d" % [int(resident.tile[0]), int(resident.tile[1])]
        rows.add_child(menu.label(assignment, 13))
    rows.add_child(menu.label("New assignment", 13))
    var choices := city_options(rows, "CitizenOptions", "CityCitizenChoice")
    var apply: Button = menu.action(rows, "Assign citizen", shell.apply_citizen)
    apply.name = "CityApplyCitizen"
    apply.disabled = choices.selected < 0
    if apply.disabled:
        choices.text = "Choose assignment"
    choices.item_selected.connect(func(_index): apply.disabled = false)
    if not shell.city_feedback.is_empty():
        rows.add_child(menu.label(shell.city_feedback, 12))


func citizen_portrait(resident: Dictionary, index: int, era: int) -> Control:
    var head := TextureButton.new()
    head.ignore_texture_size = true
    head.stretch_mode = TextureButton.STRETCH_KEEP_ASPECT_CENTERED
    head.custom_minimum_size = Vector2(28, 28)
    head.texture_normal = interface.citizen_texture(era, int(resident.citizen_type), int(resident.mood), resident.default)
    head.name = "CityPortrait%d" % index
    if resident.default:
        head.tooltip_text = "%s %s" % [CITIZEN_MOODS[clampi(int(resident.mood), 0, 2)], resident.name]
        if resident.tile is Array:
            head.tooltip_text += " · Tile %d, %d" % [int(resident.tile[0]), int(resident.tile[1])]
    else:
        add_specialist_effects(head, resident)
    head.pressed.connect(shell.click_city_portrait.bind(index, not resident.default))
    if index != shell.selected_resident:
        return head
    var selected := PanelContainer.new()
    var highlight := StyleBoxFlat.new()
    highlight.bg_color = Color("#d9ad54")
    highlight.set_corner_radius_all(3)
    selected.add_theme_stylebox_override("panel", highlight)
    selected.add_child(head)
    return selected


func add_specialist_effects(head: TextureButton, resident: Dictionary) -> void:
    var details := PackedStringArray([str(resident.name)])
    var icons: Array[Texture2D] = []
    for index in SPECIALIST_EFFECTS.size():
        var amount := int(resident.effects[index])
        if amount == 0:
            continue
        var effect: Array = SPECIALIST_EFFECTS[index]
        details.append("%s %+d" % [effect[0], amount])
        var spec: Dictionary = shell.hud_art.get("icons", {}).get(effect[1], {})
        if amount > 0 and not spec.is_empty():
            var crop: Array = spec.crop_region
            var icon: Texture2D = interface.campaign_texture(spec.path, Rect2(crop[0], crop[1], crop[2], crop[3]))
            if icon != null:
                for _copy in mini(5, amount):
                    icons.append(icon)
    head.tooltip_text = " · ".join(details) + "\nClick to cycle available specialties"
    if icons.is_empty():
        return
    var strip := HBoxContainer.new()
    strip.name = "SpecialistEffects"
    strip.mouse_filter = Control.MOUSE_FILTER_IGNORE
    strip.alignment = BoxContainer.ALIGNMENT_CENTER
    strip.add_theme_constant_override("separation", 0)
    head.add_child(strip)
    strip.set_anchors_and_offsets_preset(Control.PRESET_BOTTOM_WIDE)
    var size := minf(13.0, floorf(head.custom_minimum_size.x / icons.size()))
    strip.offset_top = -size
    for icon in icons:
        var effect := image(icon, size)
        effect.custom_minimum_size.x = size
        strip.add_child(effect)


func city_options(rows: VBoxContainer, panel_node: String, node_name: String) -> OptionButton:
    var source := shell.get_node("CanvasLayer/AdvisorPanel/" + panel_node) as OptionButton
    var options: OptionButton = interface.options_for(source)
    options.name = node_name
    options.fit_to_longest_item = false
    options.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    options.custom_minimum_size.y = 31
    menu.style_button(options)
    rows.add_child(options)
    return options


func add_economy(rows: VBoxContainer, data: Dictionary) -> void:
    if shell.unit_data.get("harbor_trade", false):
        var exchange: Button = menu.action(rows, "Harbor Exchange", interface.show_harbor_exchange.bind(int(data.id), "food", "city"))
        exchange.name = "CityHarborExchange"
        exchange.tooltip_text = "Compare food deliveries to this city"
    var food: Dictionary = data.food
    var production: Dictionary = data.production
    var commerce: Dictionary = data.commerce
    rows.add_child(menu.label("Food %d produced  •  %d eaten  (%+d)" %
        [int(food.produced), int(food.consumed), int(food.surplus)], 13))
    if data.get("is_village", false):
        rows.add_child(menu.label("Taxes %d gold" % int(commerce.taxes), 13))
    else:
        rows.add_child(menu.label("Shields %d useful  •  %d waste" % [int(production.useful), int(production.lost)], 13))
        rows.add_child(menu.label("%d tax  •  %d science  •  %d luxury" %
            [int(commerce.taxes), int(commerce.beakers), int(commerce.happiness)], 13))
        rows.add_child(menu.label("Rates %d%% science  •  %d%% luxury" %
            [int(commerce.science_rate) * 10, int(commerce.luxury_rate) * 10], 13))
    rows.add_child(menu.label("Corruption %d  •  Wealth %+d gold" % [int(commerce.corrupted), int(commerce.wealth)], 13))
    var upkeep := "Maintenance %d gold" % int(commerce.maintenance)
    if int(commerce.tourism) > 0:
        upkeep += "  •  Tourism +%d" % int(commerce.tourism)
    var costs: Label = menu.label(upkeep, 13)
    costs.name = "CityCommerceCosts"
    rows.add_child(costs)
    var capacity := int(food.box)
    var stored := int(food.stored)
    var retained := clampi(int(food.retained), 0, mini(capacity, stored))
    var loss := mini(stored, maxi(0, -int(food.surplus)))
    var label: Label = menu.label("Food stored  %d / %d" % [stored, capacity], 14)
    label.name = "CityFoodStorage"
    label.mouse_filter = Control.MOUSE_FILTER_STOP
    label.tooltip_text = "%d of %d food stored" % [stored, capacity]
    if loss > 0:
        label.tooltip_text += "  •  Losing %d per turn" % loss
    if retained > 0:
        label.tooltip_text += "  •  Granary holds %d" % retained
    rows.add_child(label)
    var regular := stored - retained
    var regular_loss := mini(loss, regular)
    storage_slots(rows, capacity - retained, regular, regular_loss, FOOD_ICONS)
    if retained > 0:
        rows.add_child(menu.label("Granary holds %d" % retained, 12))
        storage_slots(rows, retained, retained, loss - regular_loss, FOOD_ICONS)
    var growth := "Not growing"
    if bool(food.blocked_by_size):
        growth = "Village population limit reached" if food.get("village_limit") != null else "Growth blocked at current city size"
    elif food.turns != null:
        growth = "Starving" if int(food.turns) < 0 else "Growth in %s" % turns(int(food.turns))
        if int(food.population_gain) > 1:
            growth += " (+%d)" % int(food.population_gain)
    rows.add_child(menu.label(growth, 13))


func storage_slots(parent: VBoxContainer, capacity: int, stored: int, loss: int, icons: Array[Rect2]) -> void:
    if capacity <= 0:
        return
    var slots := HFlowContainer.new()
    slots.add_theme_constant_override("h_separation", 2)
    slots.add_theme_constant_override("v_separation", 2)
    parent.add_child(slots)
    var each := maxi(1, ceili(float(capacity) / 32.0))
    for index in ceili(float(capacity) / each):
        var amount := index * each
        var icon := 0 if amount >= stored else 2 if amount >= stored - loss else 1
        var texture: TextureRect = image(interface.classic("Art/city screen/CityIcons.pcx", icons[icon]), 12)
        texture.custom_minimum_size.x = 12
        slots.add_child(texture)


func add_inventory(rows: VBoxContainer, data: Dictionary) -> void:
    var entries: Array = []
    for building in data.buildings:
        var tooltip := "Improvement: %s" % building.name
        if building.unit_turns != null:
            tooltip += "\nNext %s in %s" % [building.unit, turns(int(building.unit_turns))]
        entries.append({"label": building.name, "icon": interface.building_texture(int(building.icon)),
            "tooltip": tooltip})
    for resource in data.resources:
        var identifier := int(resource.icon)
        var icon: Texture2D = interface.classic("Art/resources.pcx", Rect2(identifier % 6 * 50, identifier / 6 * 50, 50, 50))
        var kind := "Strategic resource" if int(resource.kind) == 2 else "Luxury"
        var label := "%s ×%d" % [resource.name, int(resource.count)]
        entries.append({"label": label, "icon": icon, "tooltip": "%s: %s" % [kind, label]})
    rows.add_child(menu.label("Improvements & resources", 13))
    inventory_list(rows, entries, "None", "CityInventory")

    entries = []
    for unit in data.garrison:
        var label := "%s  %d/%d HP" % [unit.name, int(unit.hp), int(unit.max_hp)]
        var tooltip := str(unit.description)
        if not str(unit.aboard).is_empty():
            tooltip += "\nAboard " + str(unit.aboard)
        elif unit.fortified:
            tooltip += "\nFortified"
        entries.append({"label": label, "icon": interface.unit_stack_texture(int(unit.icon)), "tooltip": tooltip})
    rows.add_child(menu.label("Garrison (%d)" % entries.size(), 13))
    inventory_list(rows, entries, "No units", "CityGarrison")


func inventory_list(rows: VBoxContainer, entries: Array, empty: String, list_name: String) -> void:
    var list := ItemList.new()
    list.name = list_name
    list.custom_minimum_size.y = 70
    list.fixed_icon_size = Vector2i(23, 23)
    list.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    list.add_theme_color_override("font_color", Color("#30241a"))
    list.add_theme_font_size_override("font_size", 13)
    var style := StyleBoxFlat.new()
    style.bg_color = Color("#e8d8b7")
    style.set_content_margin_all(4)
    list.add_theme_stylebox_override("panel", style)
    rows.add_child(list)
    for entry in entries:
        var index := list.add_item(entry.label, entry.icon)
        list.set_item_tooltip(index, entry.tooltip)
    if entries.is_empty():
        list.add_item(empty, null, false)


func add_production(rows: VBoxContainer, data: Dictionary) -> void:
    var production: Dictionary = data.production
    var icon: Texture2D = null if production.kind == "none" else interface.production_choice_icon(production)
    var avatar := image(icon, 44)
    if production.kind == "unit":
        var frame = interface.atlas.load_unit(str(production.art))
        if frame is Dictionary and frame.has("base"):
            avatar.texture = frame.base
            var clothing := image(frame.clothing, 48)
            var palette: Texture2D = interface.atlas.load_classic("Art/Units/Palettes/ntp%02d.pcx" % int(data.owner),
                Rect2(0, 0, 1, 1), false, false)
            if palette != null:
                clothing.modulate = palette.get_image().get_pixel(0, 0)
            avatar.add_child(clothing)
            clothing.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    var current := HBoxContainer.new()
    current.add_theme_constant_override("separation", 8)
    rows.add_child(current)
    var artwork := TextureButton.new()
    artwork.ignore_texture_size = true
    artwork.stretch_mode = TextureButton.STRETCH_KEEP_ASPECT_CENTERED
    artwork.custom_minimum_size = Vector2(59, 49)
    artwork.size_flags_horizontal = Control.SIZE_SHRINK_CENTER
    var path := "Art/city screen/ProdButton.pcx"
    artwork.texture_normal = interface.classic(path, Rect2(1, 0, 114, 95))
    artwork.texture_hover = interface.classic(path, Rect2(116, 0, 115, 95))
    artwork.texture_pressed = interface.classic(path, Rect2(231, 0, 115, 95))
    artwork.tooltip_text = "Change production"
    artwork.pressed.connect(interface.show_production_menu.bind(data, artwork))
    current.add_child(artwork)
    artwork.add_child(avatar)
    avatar.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT, Control.PRESET_MODE_MINSIZE, 3)
    var description := VBoxContainer.new()
    description.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    current.add_child(description)
    description.add_child(menu.label(str(production.name), 15))
    var complete := "Production stalled"
    if production.kind == "wealth":
        complete = "Earns gold" if data.get("is_village", false) else "Converts to gold"
    var missing: Array = production.get("missing_resources", [])
    if not missing.is_empty():
        complete = "Needs " + ", ".join(missing)
    elif production.population_needed != null:
        complete = "Needs population %d" % int(production.population_needed)
    elif production.turns != null:
        complete = "Complete in %s" % turns(int(production.turns))
    var estimate: Label = menu.label(complete, 13)
    estimate.name = "CityProductionEstimate"
    description.add_child(estimate)
    if production.cost != null:
        var stored := int(production.stored)
        var cost := int(production.cost)
        rows.add_child(menu.label("Shields stored  %d / %d" % [stored, cost], 13))
        storage_slots(rows, cost, stored, 0, SHIELD_ICONS)
    menu.action(rows, "Change production", func():
        interface.show_production_menu(data, rows.get_node("CityChangeProduction"))
    ).name = "CityChangeProduction"
    var hurry: Button = menu.action(rows, "Hurry…", interface.confirm_city_hurry.bind(data))
    hurry.name = "CityHurry"
    hurry.disabled = production.cost == null


func image(value: Texture2D, height: float) -> TextureRect:
    var canvas := TextureRect.new()
    canvas.texture = value
    canvas.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
    canvas.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
    canvas.custom_minimum_size.y = height
    canvas.mouse_filter = Control.MOUSE_FILTER_IGNORE
    return canvas


func turns(count: int) -> String:
    return "%d %s" % [count, "turn" if count == 1 else "turns"]
