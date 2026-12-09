extends Control

const MENU_FRAME = preload("res://native/menu_frame.gd")
const SETTINGS_FILE = "user://world-setup.cfg"

var shell: Node
var options: Array
var quick_start := false
var autopilot := false
var settings := ConfigFile.new()
var frame: CenterContainer
var error: Label
var world: Dictionary = {}
var pending_plan: Dictionary = {}
var generation_started := 0


func _ready() -> void:
    set_process(false)
    set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    var shade := ColorRect.new()
    shade.color = Color(0.06, 0.05, 0.03, 0.75)
    add_child(shade)
    shade.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    settings.load(SETTINGS_FILE)
    if quick_start:
        page("Autopilot Mode" if autopilot else "Quick Start")
        error = frame.label("")
        error.name = "SetupError"
        frame.body.add_child(error)
        frame.action(frame.footer, "Back", close)
        begin_generation(autopilot_plan() if autopilot else quick_start_plan())
    else:
        show_world()


func page(title: String) -> void:
    if is_instance_valid(frame):
        remove_child(frame)
        frame.queue_free()
    frame = MENU_FRAME.new()
    add_child(frame)
    frame.build(title, 540.0)


func choice(parent: Container, title: String, names: Array, selected: int) -> OptionButton:
    var row := HBoxContainer.new()
    parent.add_child(row)
    var label: Label = frame.label(title)
    label.custom_minimum_size.x = 130
    row.add_child(label)
    var control := OptionButton.new()
    control.name = title.replace(" ", "")
    control.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    control.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    for name in names:
        control.add_item(str(name))
    control.select(clampi(selected, 0, control.item_count - 1))
    frame.style_button(control)
    row.add_child(control)
    return control


func preference(key: String, fallback: int) -> int:
    return int(world.get(key, settings.get_value("world", key, fallback)))


func classic_pacing() -> bool:
    return bool(world.get("classic_pacing", settings.get_value("world", "classic_pacing", true)))


func illustration(parent: Container, node_name: String, key: String) -> TextureRect:
    var preview := TextureRect.new()
    preview.name = node_name
    preview.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
    preview.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
    preview.custom_minimum_size.y = 96
    preview.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    parent.add_child(preview)
    set_illustration(preview, key)
    return preview


func set_illustration(preview: TextureRect, key: String) -> void:
    var art: Dictionary = shell.hud_art.get("world_setup", {}).get("large", {}).get(key, {})
    if art.is_empty():
        return
    var bounds: Array = art.get("crop_region", [0, 0, 0, 0])
    preview.texture = shell.hud_atlas.load_classic(art.path, Rect2(bounds[0], bounds[1], bounds[2], bounds[3]),
        false, false)


func show_world() -> void:
    page("Choose Your World")
    var form := VBoxContainer.new()
    frame.body.add_child(form)
    var sizes := []
    for data in options[2]:
        sizes.append("%s (%d × %d)" % [data[0], data[1], data[2]])
    var size := choice(form, "World Size", sizes, preference("size_id", default_size()))
    var pacing := choice(form, "Pacing", ["Classic Civ III", "Installed Rules"], 0 if classic_pacing() else 1)
    pacing.tooltip_text = "Classic Civ III starts in 4000 BC with research limits of 4 and 50 turns."
    var land := choice(form, "Landform", ["Archipelago", "Continents", "Pangaea"], preference("landform", 2))
    var ocean := choice(form, "Ocean Coverage", ["60%", "70%", "80%"], (preference("ocean", 70) - 60) / 10)
    var climate := choice(form, "Climate", ["Arid", "Normal", "Wet"], preference("climate", 1))
    var temperature := choice(form, "Temperature", ["Cool", "Temperate", "Warm"], preference("temperature", 1))
    var age := choice(form, "World Age", ["3 billion years", "4 billion years", "5 billion years"], preference("age", 4) - 3)
    var barbarians := choice(form, "Barbarians", ["None", "Sedentary", "Roaming", "Restless", "Raging"],
        preference("barbarians", 1) + 1)
    var seed_row := HBoxContainer.new()
    form.add_child(seed_row)
    var seed_label: Label = frame.label("Map Seed")
    seed_label.custom_minimum_size.x = 130
    seed_row.add_child(seed_label)
    var seed := LineEdit.new()
    seed.name = "MapSeed"
    seed.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    seed.placeholder_text = "Random"
    seed.text = str(world.seed) if world.has("seed") else ""
    seed_row.add_child(seed)
    var previews := HBoxContainer.new()
    frame.body.add_child(previews)
    var preview := illustration(previews, "LandformPreview", "")
    var climate_preview := illustration(previews, "ClimatePreview", climate.get_item_text(climate.selected).to_lower())
    var temperature_preview := illustration(previews, "TemperaturePreview",
        temperature.get_item_text(temperature.selected).to_lower())
    var age_preview := illustration(previews, "AgePreview", "billion%d" % (3 + age.selected))
    var update_preview := func(_index: int):
        var key := land.get_item_text(land.selected).to_lower() + str(60 + ocean.selected * 10)
        set_illustration(preview, key)
    land.item_selected.connect(update_preview)
    ocean.item_selected.connect(update_preview)
    update_preview.call(0)
    climate.item_selected.connect(func(index: int):
        set_illustration(climate_preview, climate.get_item_text(index).to_lower())
    )
    temperature.item_selected.connect(func(index: int):
        set_illustration(temperature_preview, temperature.get_item_text(index).to_lower())
    )
    age.item_selected.connect(func(index: int): set_illustration(age_preview, "billion%d" % (3 + index)))
    error = frame.label("")
    error.name = "SetupError"
    frame.body.add_child(error)
    frame.action(frame.footer, "Cancel", close)
    frame.action(frame.footer, "Next", func():
        var text := seed.text.strip_edges()
        if not text.is_empty() and (not text.is_valid_int() or text.to_int() < 0 or text.to_int() > 2147483647):
            error.text = "Enter a seed from 0 to 2147483647, or leave it blank for a random seed."
            return
        world.merge({
            "size_id": size.selected, "seed": randi_range(0, 2147483647) if text.is_empty() else text.to_int(),
            "landform": land.selected, "ocean": 60 + ocean.selected * 10, "climate": climate.selected,
            "temperature": temperature.selected, "age": 3 + age.selected, "barbarians": barbarians.selected - 1,
            "classic_pacing": pacing.selected == 0,
        }, true)
        show_players()
    )


func default_size() -> int:
    for index in options[2].size():
        var size: Array = options[2][index]
        if size[1] == 100 and size[2] == 100:
            return index
    return 0


func opponent_capacity(size_id: int) -> int:
    return mini(int(options[2][size_id][3]), options[0].size()) - 1


func default_opponents(size_id: int) -> int:
    var capacity := opponent_capacity(size_id)
    if not classic_pacing():
        return capacity
    var size: Array = options[2][size_id]
    # Stock Conquests starts six civilizations on an 80 × 80 map.
    var civilizations := maxi(4, roundi(float(size[1]) * float(size[2]) * 6.0 / 6400.0))
    return mini(capacity, civilizations - 1)


func quick_start_plan() -> Dictionary:
    var sizes: Array = options[2]
    var nations: Array = options[0]
    var levels: Array = options[1]
    var size := clampi(preference("size_id", default_size()), 0, sizes.size() - 1)
    var civilization := str(settings.get_value("players", "civilization", "Rome"))
    if not civilization in nations:
        civilization = str(nations[0])
    var difficulty := str(settings.get_value("players", "difficulty", "Regent"))
    if not difficulty in levels:
        difficulty = str(levels[0])
    var ocean := preference("ocean", 70)
    var saved: Array = settings.get_value("players", "opponents", [])
    var opponents: Array[String] = []
    var taken := {civilization: true}
    var defaults := default_opponents(size)
    for index in opponent_capacity(size):
        var fallback := "Random" if index < defaults else "None"
        var name := str(saved[index]) if index < saved.size() else fallback
        if name == "None" or name == "NONE":
            opponents.append("NONE")
        elif name in nations and not taken.has(name):
            opponents.append(name)
            taken[name] = true
        else:
            opponents.append("Random")
    return {
        "size_id": size, "seed": randi_range(0, 2147483647),
        "classic_pacing": classic_pacing(),
        "landform": clampi(preference("landform", 2), 0, 2),
        "ocean": ocean if ocean in [60, 70, 80] else 70,
        "climate": clampi(preference("climate", 1), 0, 2),
        "temperature": clampi(preference("temperature", 1), 0, 2),
        "age": clampi(preference("age", 4), 3, 5),
        "barbarians": clampi(preference("barbarians", 1), -1, 3),
        "civilization": civilization, "difficulty": difficulty, "opponents": opponents,
        "domination": bool(settings.get_value("players", "domination", true)),
        "conquest": bool(settings.get_value("players", "conquest", true)),
    }


func autopilot_plan() -> Dictionary:
    var nations: Array = options[0]
    var levels: Array = options[1]
    var sizes: Array = options[2]
    var size := 0
    for index in sizes.size():
        if sizes[index][1] == 80 and sizes[index][2] == 80:
            size = index
            break
    var opponent_count := mini(29, default_opponents(size))
    var requested := OS.get_environment("OPENCIV3_AUTOPILOT_MAP_SIZE")
    if not requested.is_empty():
        var found := false
        for index in sizes.size():
            if requested == "%dx%d" % [int(sizes[index][1]), int(sizes[index][2])]:
                size = index
                found = true
                break
        if not found:
            push_warning("Autopilot map size %s is unavailable in the installed rules." % requested)
    var opponents: Array[String] = []
    opponents.resize(mini(opponent_count, opponent_capacity(size)))
    opponents.fill("Random")
    return {
        "size_id": size, "seed": randi_range(0, 2147483647),
        "classic_pacing": classic_pacing(),
        "landform": 2, "ocean": 60, "age": 4, "climate": 1, "temperature": 1, "barbarians": 1,
        "civilization": str(nations.pick_random()), "difficulty": str(levels[mini(2, levels.size() - 1)]),
        "opponents": opponents, "domination": true, "conquest": true,
    }


func show_players() -> void:
    page("Choose Your Civilization")
    var nations: Array = options[0]
    var levels: Array = options[1]
    var player := choice(frame.body, "Civilization", nations, nations.find(settings.get_value("players", "civilization", "Rome")))
    var difficulty := choice(frame.body, "Difficulty", levels, levels.find(settings.get_value("players", "difficulty", "Regent")))
    var charter := CheckButton.new()
    charter.name = "MerchantCharter"
    charter.text = "Start with a merchant charter"
    charter.button_pressed = true
    charter.visible = OS.get_environment("OPENCIV3_HARBOR_TRADE") == "1"
    frame.body.add_child(charter)
    var rules := HBoxContainer.new()
    frame.body.add_child(rules)
    var domination := CheckButton.new()
    domination.text = "Domination victory"
    domination.button_pressed = bool(settings.get_value("players", "domination", true))
    rules.add_child(domination)
    var conquest := CheckButton.new()
    conquest.text = "Conquest victory"
    conquest.button_pressed = bool(settings.get_value("players", "conquest", true))
    rules.add_child(conquest)
    var opponent_box := VBoxContainer.new()
    frame.body.add_child(opponent_box)
    var opponents: Array[OptionButton] = []
    var saved: Array = settings.get_value("players", "opponents", [])
    var size := int(world.size_id)
    var defaults := default_opponents(size)
    for index in opponent_capacity(size):
        var names := ["Random", "None"] + nations
        var fallback := "Random" if index < defaults else "None"
        var name := str(saved[index]) if index < saved.size() else fallback
        var selected: int = names.find("None" if name == "NONE" else name)
        opponents.append(choice(opponent_box, "Opponent %d" % (index + 1), names, selected))
    var refresh_opponents := func(_index: int): update_opponents(player, opponents)
    player.item_selected.connect(refresh_opponents)
    for opponent in opponents:
        opponent.item_selected.connect(refresh_opponents)
    update_opponents(player, opponents)
    var bulk := HBoxContainer.new()
    frame.body.add_child(bulk)
    frame.action(bulk, "Random Opponents", func():
        for opponent in opponents:
            opponent.select(0)
        update_opponents(player, opponents)
    )
    frame.action(bulk, "No Opponents", func():
        for opponent in opponents:
            opponent.select(1)
        update_opponents(player, opponents)
    )
    error = frame.label("")
    error.name = "SetupError"
    frame.body.add_child(error)
    frame.action(frame.footer, "Back", show_world)
    var start: Button = frame.action(frame.footer, "Start Game", func():
        if not pending_plan.is_empty():
            return
        var plan := world.duplicate()
        var selected_opponents: Array[String] = []
        for opponent in opponents:
            var name := opponent.get_item_text(opponent.selected)
            selected_opponents.append("NONE" if name == "None" else name)
        plan.merge({"civilization": player.get_item_text(player.selected),
            "difficulty": difficulty.get_item_text(difficulty.selected), "opponents": selected_opponents,
            "domination": domination.button_pressed, "conquest": conquest.button_pressed}, true)
        if charter.visible:
            plan["merchant_charter"] = charter.button_pressed
        begin_generation(plan)
    )
    start.name = "StartWorld"


func begin_generation(plan: Dictionary) -> void:
    var failure: String = shell.game.begin_world_generation(JSON.stringify(plan))
    if not failure.is_empty():
        error.text = failure
        return
    pending_plan = plan
    generation_started = Time.get_ticks_msec()
    error.text = "Generating world…"
    set_generation_controls_enabled(false)
    set_process(true)


func set_generation_controls_enabled(enabled: bool) -> void:
    for button: BaseButton in frame.find_children("*", "BaseButton", true, false):
        button.disabled = not enabled


func _process(_delta: float) -> void:
    var result: String = shell.game.finish_world_generation()
    if result.is_empty():
        var seconds := floori((Time.get_ticks_msec() - generation_started) / 1000.0)
        if seconds > 0:
            error.text = "Generating world… (%d s)" % seconds
        return
    set_process(false)
    if result.begins_with("New game error:"):
        pending_plan.clear()
        error.text = result
        set_generation_controls_enabled(true)
        return
    if autopilot:
        shell.start_autopilot(result, pending_plan)
        return
    if not quick_start:
        for key in world:
            if key != "seed":
                settings.set_value("world", key, pending_plan[key])
        for key in ["civilization", "difficulty", "opponents", "domination", "conquest"]:
            settings.set_value("players", key, pending_plan[key])
        settings.save(SETTINGS_FILE)
    shell.enter_campaign(result)
    shell.show_dawn_of_civilization()


func update_opponents(player: OptionButton, opponents: Array[OptionButton]) -> void:
    var taken := {player.selected + 2: true}
    for opponent in opponents:
        if opponent.selected < 2:
            continue
        if taken.has(opponent.selected):
            opponent.select(0)
        else:
            taken[opponent.selected] = true
    for opponent in opponents:
        for index in range(2, opponent.item_count):
            opponent.set_item_disabled(index, index != opponent.selected and taken.has(index))


func close() -> void:
    queue_free()
