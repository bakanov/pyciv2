extends Node

@onready var status: Label = $CanvasLayer/Status
@onready var advisor_panel: Panel = $CanvasLayer/AdvisorPanel
@onready var advisor_report: RichTextLabel = $CanvasLayer/AdvisorPanel/Report
@onready var command_input: LineEdit = $CanvasLayer/CommandInput

var game: Node
var status_poll = 0.0
var turns_remaining = 0
var selected_city = 0
var selected_resident = 0
var refreshing_production = false
var native_menu: Node
var native_interface: Control
var hud_status: Label
var unit_status: Label
var unit_buttons: Dictionary = {}
var unit_data: Dictionary = {}


func hud_button(parent: Control, text: String, action: Callable) -> Button:
    var button = Button.new()
    button.text = text
    button.add_theme_font_size_override("font_size", 11)
    button.add_theme_color_override("font_color", Color.WHITE)
    parent.add_child(button)
    button.pressed.connect(action)
    return button


func build_native_hud() -> void:
    var hud = Control.new()
    hud.name = "GameHUD"
    hud.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    $CanvasLayer.add_child(hud)
    var top_background = ColorRect.new()
    top_background.set_anchors_and_offsets_preset(Control.PRESET_TOP_WIDE)
    top_background.offset_left = 8
    top_background.offset_top = 8
    top_background.offset_right = -8
    top_background.offset_bottom = 56
    top_background.color = Color(0.06, 0.06, 0.08, 0.92)
    top_background.mouse_filter = Control.MOUSE_FILTER_IGNORE
    hud.add_child(top_background)
    var bottom_background = ColorRect.new()
    bottom_background.set_anchors_and_offsets_preset(Control.PRESET_BOTTOM_WIDE)
    bottom_background.offset_left = 8
    bottom_background.offset_top = -56
    bottom_background.offset_right = -8
    bottom_background.offset_bottom = -8
    bottom_background.color = Color(0.06, 0.06, 0.08, 0.92)
    bottom_background.mouse_filter = Control.MOUSE_FILTER_IGNORE
    hud.add_child(bottom_background)
    var top = HBoxContainer.new()
    top.set_anchors_and_offsets_preset(Control.PRESET_TOP_WIDE)
    top.offset_left = 12
    top.offset_top = 12
    top.offset_right = -12
    top.offset_bottom = 52
    top.add_theme_constant_override("separation", 6)
    hud.add_child(top)
    hud_status = Label.new()
    hud_status.text = "Preparing game…"
    hud_status.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    hud_status.custom_minimum_size = Vector2(280, 0)
    hud_status.clip_text = true
    hud_status.add_theme_font_size_override("font_size", 12)
    hud_status.add_theme_color_override("font_color", Color.WHITE)
    top.add_child(hud_status)
    hud_button(top, "Game Menu", func(): show_advisor("help"))
    hud_button(top, "Map", func(): show_advisor("map"))
    hud_button(top, "Palace", func(): show_advisor("cities"))
    hud_button(top, "Victory", func(): show_advisor("victory"))
    hud_button(top, "Diplomacy", show_diplomacy)
    hud_button(top, "Economy", show_economy)
    hud_button(top, "Save Game", func(): status.text = game.save_game("user://openciv3-native.c7native"))
    hud_button(top, "Research", show_research)
    hud_button(top, "End Turn", func(): status.text = game.command("end"))
    var bottom = HBoxContainer.new()
    bottom.set_anchors_and_offsets_preset(Control.PRESET_BOTTOM_WIDE)
    bottom.offset_left = 12
    bottom.offset_top = -52
    bottom.offset_right = -12
    bottom.offset_bottom = -12
    bottom.add_theme_constant_override("separation", 6)
    hud.add_child(bottom)
    unit_status = Label.new()
    unit_status.text = "Select a unit"
    unit_status.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    unit_status.add_theme_font_size_override("font_size", 13)
    unit_status.add_theme_color_override("font_color", Color.WHITE)
    bottom.add_child(unit_status)
    unit_buttons.found = hud_button(bottom, "Found City", func(): status.text = game.command("found Rome"))
    unit_buttons.center = hud_button(bottom, "Center", center_selected_unit)
    unit_buttons.skip = hud_button(bottom, "Skip", func(): status.text = game.command("skip"))
    unit_buttons.next = hud_button(bottom, "Next Unit", func(): status.text = game.next_unit())
    unit_buttons.wait = hud_button(bottom, "Wait", func(): status.text = game.wait_unit())
    unit_buttons.fortify = hud_button(bottom, "Fortify", func(): status.text = game.command("fortify"))
    unit_buttons.automate = hud_button(bottom, "Automate", func(): status.text = game.command("automate"))
    unit_buttons.explore = hud_button(bottom, "Explore", func(): status.text = game.command("explore"))
    unit_buttons.disband = hud_button(bottom, "Disband", func(): status.text = game.command("disband"))
    var style = StyleBoxFlat.new()
    style.bg_color = Color(0.06, 0.06, 0.08, 0.92)
    top.add_theme_stylebox_override("panel", style)
    bottom.add_theme_stylebox_override("panel", style)
    hud.visible = false


func center_selected_unit() -> void:
    if int(unit_data.get("selected", -1)) >= 0:
        game.center_on_tile(int(unit_data.x), int(unit_data.y))


func refresh_unit_hud() -> void:
    if unit_status == null:
        return
    var data = JSON.parse_string(game.unit_interface())
    if not data is Dictionary:
        return
    unit_data = data
    var selected = int(data.get("selected", -1)) >= 0
    var available = int(data.get("available", 0))
    if not selected:
        unit_status.text = "Select a unit" if available > 0 else "No units need orders"
        unit_status.text += "  •  " + str(available) + " awaiting orders"
    else:
        var moves = float(data.moves)
        var move_text = str(int(moves)) if is_equal_approx(moves, round(moves)) else "%.1f" % moves
        var summary = str(data.name) + "  •  HP " + str(int(data.hp)) + "/" + str(int(data.max_hp))
        summary += "  •  Moves " + move_text + "  •  (" + str(int(data.x)) + "," + str(int(data.y)) + ")"
        if int(data.stack) > 1:
            summary += "  •  " + str(int(data.stack)) + " here; click to cycle"
        if data.fortified:
            summary += "  •  Fortified"
        if data.automating:
            summary += "  •  Automated"
        if data.exploring:
            summary += "  •  Exploring"
        if not str(data.worker_job).is_empty():
            summary += "  •  " + str(data.worker_job)
        unit_status.text = summary
    unit_buttons.found.disabled = not selected or not data.can_found
    unit_buttons.center.disabled = not selected
    unit_buttons.skip.disabled = not selected
    unit_buttons.next.disabled = available == 0
    unit_buttons.wait.disabled = not selected or not data.can_wait
    unit_buttons.fortify.disabled = not selected or not data.can_fortify or data.fortified
    unit_buttons.automate.disabled = not selected or not data.can_automate
    unit_buttons.automate.text = "Stop Automation" if selected and data.automating else "Automate"
    unit_buttons.explore.disabled = not selected or not data.can_explore
    unit_buttons.explore.text = "Stop Exploring" if selected and data.exploring else "Explore"
    unit_buttons.disband.disabled = not selected or not data.can_disband


func show_native_hud() -> void:
    for child in $CanvasLayer.get_children():
        if child.name != "GameHUD":
            child.visible = false
    $CanvasLayer/GameHUD.visible = true


func close_native_menu() -> void:
    $CanvasLayer.visible = true
    $CanvasLayer/MainMenu.visible = false
    if native_menu != null:
        native_menu.queue_free()
        native_menu = null


func start_menu_game() -> void:
    close_native_menu()
    show_native_hud()
    selected_city = 0
    selected_resident = 0
    status.text = game.start_with_options($CanvasLayer/Civilization.text, $CanvasLayer/Difficulty.text)


func load_menu_game() -> void:
    close_native_menu()
    show_native_hud()
    selected_city = 0
    selected_resident = 0
    status.text = game.load_game("user://openciv3-native.c7native")


func start_scenario(path: String) -> void:
    close_native_menu()
    show_native_hud()
    selected_city = 0
    selected_resident = 0
    status.text = game.load_biq(path)


func _input(event: InputEvent) -> void:
    if game == null:
        return
    if event is InputEventKey:
        if not event.pressed or event.echo:
            return
        if event.keycode == KEY_F1:
            show_advisor("help")
        elif event.keycode == KEY_F:
            status.text = game.command("fortify")
        elif event.keycode == KEY_S:
            status.text = game.command("skip")
        elif event.keycode == KEY_E:
            status.text = game.command("end")
        elif event.keycode == KEY_N:
            status.text = game.next_unit()
        elif event.keycode == KEY_W:
            status.text = game.wait_unit()
        elif event.keycode == KEY_C:
            center_selected_unit()
    elif event is InputEventMouseButton:
        if not event.pressed:
            return
        if event.button_index == MOUSE_BUTTON_WHEEL_UP:
            game.get_node("Map").zoom_by(1.25)
        elif event.button_index == MOUSE_BUTTON_WHEEL_DOWN:
            game.get_node("Map").zoom_by(0.8)


func _process(delta: float) -> void:
    status_poll += delta
    if game == null or status_poll < 0.05:
        return
    status_poll = 0.0
    if turns_remaining > 0:
        status.text = game.auto_play(1)
        turns_remaining -= 1
        if status.text.contains(" proposed a trade; respond"):
            turns_remaining = 0
            show_trade_offer()
    status.text = "\n".join(game.native_status().split("\n").slice(0, 3))
    if hud_status != null:
        hud_status.text = status.text
    refresh_unit_hud()


func run_command() -> void:
    status.text = game.command(command_input.text)
    command_input.clear()


func auto_without_interaction(turns: int) -> String:
    var report = ""
    var remaining = turns
    while remaining > 0:
        report = game.auto_play(min(10, remaining))
        var status_text = game.native_status()
        if not status_text.contains("Turn "):
            break
        var current_turn = int(status_text.split("Turn ")[1].split(" ")[0])
        remaining = turns - current_turn
        if report.contains(" proposed a trade; respond"):
            report = game.command("trade decline")
    return report


func show_advisor(command: String) -> void:
    advisor_report.text = game.command(command)
    native_interface.show_report(command, advisor_report.text)
    $CanvasLayer/AdvisorPanel/ProductionOptions.visible = false
    $CanvasLayer/AdvisorPanel/ApplyProduction.visible = false
    $CanvasLayer/AdvisorPanel/CitySelector.visible = false
    $CanvasLayer/AdvisorPanel/HurryProduction.visible = false
    $CanvasLayer/AdvisorPanel/CitizenOptions.visible = false
    $CanvasLayer/AdvisorPanel/ResidentOptions.visible = false
    $CanvasLayer/AdvisorPanel/ApplyCitizen.visible = false
    $CanvasLayer/AdvisorPanel/ResearchOptions.visible = false
    $CanvasLayer/AdvisorPanel/ApplyResearch.visible = false
    $CanvasLayer/AdvisorPanel/WorkerJobs.visible = false
    $CanvasLayer/AdvisorPanel/ApplyWorkerJob.visible = false
    $CanvasLayer/AdvisorPanel/ScienceRate.visible = false
    $CanvasLayer/AdvisorPanel/LuxuryRate.visible = false
    $CanvasLayer/AdvisorPanel/ApplyEconomy.visible = false
    $CanvasLayer/AdvisorPanel/GovernmentOptions.visible = false
    $CanvasLayer/AdvisorPanel/ApplyGovernment.visible = false
    $CanvasLayer/AdvisorPanel/StartRevolution.visible = false
    $CanvasLayer/AdvisorPanel/ContactOptions.visible = false
    $CanvasLayer/AdvisorPanel/DeclareWar.visible = false
    $CanvasLayer/AdvisorPanel/SignPeace.visible = false
    $CanvasLayer/AdvisorPanel/GrantPassage.visible = false
    $CanvasLayer/AdvisorPanel/AcceptTrade.visible = false
    $CanvasLayer/AdvisorPanel/DeclineTrade.visible = false


func show_production() -> void:
    refreshing_production = true
    var cities = $CanvasLayer/AdvisorPanel/CitySelector
    cities.clear()
    for line in game.command("cities").split("\n", false):
        var fields = line.strip_edges().split(" ", false)
        if fields.size() < 2 or not fields[0].is_valid_int():
            continue
        var identifier = int(fields[0])
        cities.add_item(line.strip_edges().split("(")[0].strip_edges(), identifier)
        if identifier == selected_city:
            cities.select(cities.item_count - 1)
    var options = $CanvasLayer/AdvisorPanel/ProductionOptions
    options.clear()
    for line in game.command("produce " + str(selected_city)).split("\n", false):
        if line.ends_with("production options:"):
            continue
        var name = line.split(" [")[0].split(" · ")[0]
        options.add_item(name)
        options.set_item_metadata(options.item_count - 1, name)
    show_advisor("produce " + str(selected_city))
    var hurry_cost = game.command("hurrycost " + str(selected_city))
    if not hurry_cost.begins_with("Native command error"):
        advisor_report.text += "\n" + hurry_cost
    cities.visible = true
    options.visible = true
    $CanvasLayer/AdvisorPanel/ApplyProduction.visible = true
    $CanvasLayer/AdvisorPanel/HurryProduction.visible = true
    var resident_options = $CanvasLayer/AdvisorPanel/ResidentOptions
    resident_options.clear()
    var population = 0
    for line in game.command("cities").split("\n", false):
        var fields = line.strip_edges().split(" ", false)
        if fields.size() < 2 or not fields[0].is_valid_int() or not line.contains("pop "):
            continue
        if int(fields[0]) == selected_city:
            population = int(line.split("pop ")[1].strip_edges().split(" ")[0])
    if selected_resident >= population:
        selected_resident = max(0, population - 1)
    for resident in range(population):
        resident_options.add_item("Resident " + str(resident), resident)
        if resident == selected_resident:
            resident_options.select(resident)
    resident_options.visible = true
    var citizen_options = $CanvasLayer/AdvisorPanel/CitizenOptions
    citizen_options.clear()
    for line in game.command("citizens " + str(selected_city) + " " + str(selected_resident)).split("\n", false):
        if line.contains(": "):
            citizen_options.add_item(line)
    citizen_options.visible = true
    $CanvasLayer/AdvisorPanel/ApplyCitizen.visible = true
    refreshing_production = false
    native_interface.show_city()


func apply_production() -> void:
    var options = $CanvasLayer/AdvisorPanel/ProductionOptions
    if options.selected < 0:
        return
    status.text = game.command("produce " + str(selected_city) + " " + str(options.get_item_metadata(options.selected)))
    show_production()


func apply_citizen() -> void:
    var options = $CanvasLayer/AdvisorPanel/CitizenOptions
    if options.selected < 0:
        return
    status.text = game.command("citizen " + str(selected_city) + " " + str(selected_resident) + " " + str(options.selected))
    show_production()


func hurry_production() -> void:
    status.text = game.command("hurry " + str(selected_city))
    show_production()


func select_production_city(index: int) -> void:
    if refreshing_production:
        return
    var city = $CanvasLayer/AdvisorPanel/CitySelector.get_item_id(index)
    if city != selected_city:
        selected_resident = 0
    selected_city = city
    show_production()


func select_resident(index: int) -> void:
    if refreshing_production:
        return
    selected_resident = $CanvasLayer/AdvisorPanel/ResidentOptions.get_item_id(index)
    show_production()


func show_research() -> void:
    var options = $CanvasLayer/AdvisorPanel/ResearchOptions
    options.clear()
    var report = game.command("research")
    for line in report.split("\n", false):
        if not line.begins_with("Available: "):
            continue
        for technology in line.trim_prefix("Available: ").split(", ", false):
            options.add_item(technology)
    show_advisor("research")
    options.visible = true
    $CanvasLayer/AdvisorPanel/ApplyResearch.visible = true
    native_interface.show_science()


func apply_research() -> void:
    var options = $CanvasLayer/AdvisorPanel/ResearchOptions
    if options.selected < 0:
        return
    status.text = game.command("research " + options.get_item_text(options.selected))


func show_worker_jobs() -> void:
    var options = $CanvasLayer/AdvisorPanel/WorkerJobs
    options.clear()
    for line in game.command("work").split("\n", false):
        if not line.begins_with("Available jobs: "):
            continue
        for job in line.trim_prefix("Available jobs: ").split(", ", false):
            if job != "none":
                options.add_item(job)
    show_advisor("work")
    options.visible = true
    $CanvasLayer/AdvisorPanel/ApplyWorkerJob.visible = true


func apply_worker_job() -> void:
    var options = $CanvasLayer/AdvisorPanel/WorkerJobs
    if options.selected < 0:
        return
    status.text = game.command("work " + options.get_item_text(options.selected))


func show_economy() -> void:
    show_advisor("economy")
    $CanvasLayer/AdvisorPanel/ScienceRate.visible = true
    $CanvasLayer/AdvisorPanel/LuxuryRate.visible = true
    $CanvasLayer/AdvisorPanel/ApplyEconomy.visible = true
    native_interface.show_domestic()


func apply_economy() -> void:
    var science = int($CanvasLayer/AdvisorPanel/ScienceRate.value)
    var luxury = int($CanvasLayer/AdvisorPanel/LuxuryRate.value)
    status.text = game.command("economy " + str(science) + " " + str(luxury))


func show_government() -> void:
    var options = $CanvasLayer/AdvisorPanel/GovernmentOptions
    options.clear()
    var report = game.command("government")
    for line in report.split("\n", false):
        if line.begins_with("Available: "):
            for government in line.trim_prefix("Available: ").split(", ", false):
                options.add_item(government)
    show_advisor("government")
    options.visible = true
    $CanvasLayer/AdvisorPanel/ApplyGovernment.visible = true
    $CanvasLayer/AdvisorPanel/StartRevolution.visible = true


func apply_government() -> void:
    var options = $CanvasLayer/AdvisorPanel/GovernmentOptions
    if options.selected < 0:
        return
    status.text = game.command("government " + options.get_item_text(options.selected))
    show_government()


func start_revolution() -> void:
    status.text = game.command("revolution")
    show_government()


func show_diplomacy() -> void:
    var options = $CanvasLayer/AdvisorPanel/ContactOptions
    options.clear()
    var report = game.command("contacts")
    for line in report.split("\n", false):
        if not line.begins_with("Contacts: "):
            continue
        for contact in line.trim_prefix("Contacts: ").split(", ", false):
            if contact != "none":
                options.add_item(contact)
                var civilization = contact.split(" (")[0]
                options.set_item_metadata(options.item_count - 1, civilization)
    show_advisor("contacts")
    options.visible = true
    $CanvasLayer/AdvisorPanel/DeclareWar.visible = true
    $CanvasLayer/AdvisorPanel/SignPeace.visible = true
    $CanvasLayer/AdvisorPanel/GrantPassage.visible = true
    native_interface.show_diplomacy()


func declare_war() -> void:
    var options = $CanvasLayer/AdvisorPanel/ContactOptions
    if options.selected < 0:
        return
    status.text = game.command("war " + str(options.get_item_metadata(options.selected)))
    show_diplomacy()


func sign_peace() -> void:
    var options = $CanvasLayer/AdvisorPanel/ContactOptions
    if options.selected < 0:
        return
    status.text = game.command("peace " + str(options.get_item_metadata(options.selected)))
    show_diplomacy()


func grant_passage() -> void:
    var options = $CanvasLayer/AdvisorPanel/ContactOptions
    if options.selected < 0:
        return
    status.text = game.command("passage " + str(options.get_item_metadata(options.selected)))
    show_diplomacy()


func show_trade_offer() -> void:
    show_advisor("contacts")
    advisor_report.text = game.native_status()
    native_interface.show_trade_offer()
    $CanvasLayer/AdvisorPanel/AcceptTrade.visible = true
    $CanvasLayer/AdvisorPanel/DeclineTrade.visible = true


func respond_to_trade(action: String) -> void:
    status.text = game.command("trade " + action)
    advisor_panel.visible = false
    if status.text.contains(" proposed a trade; respond"):
        show_trade_offer()


func _ready() -> void:
    for button in $CanvasLayer.find_children("*", "Button", true, false):
        button.add_theme_color_override("font_color", Color(0.85, 0.92, 1.0))
        button.add_theme_font_size_override("font_size", 18)
    $CanvasLayer/Civilization.clear()
    for civilization in ["Rome", "China", "Carthage", "Korea"]:
        $CanvasLayer/Civilization.add_item(civilization)
    $CanvasLayer/Civilization.select(0)
    $CanvasLayer/Difficulty.clear()
    for difficulty in ["Chieftain", "Warlord", "Regent", "Monarch", "Emperor", "Deity"]:
        $CanvasLayer/Difficulty.add_item(difficulty)
    $CanvasLayer/Difficulty.select(0)
    $CanvasLayer/NewGame.pressed.connect(func():
        turns_remaining = 0
        selected_city = 0
        selected_resident = 0
        status.text = game.start_with_options($CanvasLayer/Civilization.text, $CanvasLayer/Difficulty.text)
    )
    game = ClassDB.instantiate("PythonGame")
    add_child(game)
    build_native_hud()
    native_interface = Control.new()
    native_interface.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    native_interface.set_script(load("res://native/native_interface.gd"))
    native_interface.shell = self
    $CanvasLayer.add_child(native_interface)
    native_interface.visible = false
    if (OS.get_cmdline_user_args().size() <= 1 or OS.get_cmdline_user_args().has("--menu-smoke")
            or OS.get_cmdline_user_args().has("--menu-load")):
        $CanvasLayer/MainMenu.visible = false
        $CanvasLayer.visible = false
        native_menu = load("res://UIElements/MainMenu/main_menu.tscn").instantiate()
        native_menu.set_script(load("res://native/native_main_menu.gd"))
        native_menu.shell = self
        add_child(native_menu)
        status.text = "Native graphical mode"
    else:
        status.text = game.start_campaign()
    $CanvasLayer/MainMenu/StartMenu.pressed.connect(start_menu_game)
    $CanvasLayer/MainMenu/LoadMenu.pressed.connect(load_menu_game)
    $CanvasLayer/MainMenu/QuitMenu.pressed.connect(func(): get_tree().quit())
    $CanvasLayer/RunTurns.pressed.connect(func(): turns_remaining = 10)
    $CanvasLayer/PauseTurns.pressed.connect(func():
        turns_remaining = 0 if turns_remaining > 0 else 10
    )
    $CanvasLayer/EndTurn.pressed.connect(func(): status.text = game.command("end"))
    $CanvasLayer/Fortify.pressed.connect(func(): status.text = game.command("fortify"))
    $CanvasLayer/SkipUnit.pressed.connect(func(): status.text = game.command("skip"))
    $CanvasLayer/ProduceArcher.pressed.connect(func(): status.text = game.command("produce " + str(selected_city) + " Warrior"))
    $CanvasLayer/ProduceSettler.pressed.connect(func(): status.text = game.command("produce " + str(selected_city) + " Settler"))
    $CanvasLayer/ProduceBarracks.pressed.connect(func(): status.text = game.command("produce " + str(selected_city) + " Barracks"))
    $CanvasLayer/ProduceWealth.pressed.connect(func(): status.text = game.command("produce " + str(selected_city) + " Wealth"))
    $CanvasLayer/CityOptions.pressed.connect(show_production)
    $CanvasLayer/AdvisorPanel/ApplyProduction.pressed.connect(apply_production)
    $CanvasLayer/AdvisorPanel/HurryProduction.pressed.connect(hurry_production)
    $CanvasLayer/AdvisorPanel/ApplyCitizen.pressed.connect(apply_citizen)
    $CanvasLayer/AdvisorPanel/ResidentOptions.item_selected.connect(select_resident)
    $CanvasLayer/AdvisorPanel/CitySelector.item_selected.connect(select_production_city)
    $CanvasLayer/ResearchMasonry.pressed.connect(func(): status.text = game.command("research Masonry"))
    $CanvasLayer/WorkerOptions.pressed.connect(show_worker_jobs)
    $CanvasLayer/AdvisorPanel/ApplyWorkerJob.pressed.connect(apply_worker_job)
    $CanvasLayer/BuildRoad.pressed.connect(func(): status.text = game.command("work Road"))
    $CanvasLayer/ScienceAdvisor.pressed.connect(show_research)
    $CanvasLayer/AdvisorPanel/ApplyResearch.pressed.connect(apply_research)
    $CanvasLayer/DomesticAdvisor.pressed.connect(show_economy)
    $CanvasLayer/AdvisorPanel/ApplyEconomy.pressed.connect(apply_economy)
    $CanvasLayer/EconomyResearch.pressed.connect(func(): status.text = game.command("economy 10 0"))
    $CanvasLayer/EconomyMixed.pressed.connect(func(): status.text = game.command("economy 8 1"))
    $CanvasLayer/VictoryAdvisor.pressed.connect(func(): show_advisor("victory"))
    $CanvasLayer/UnitRoster.pressed.connect(func(): show_advisor("units"))
    $CanvasLayer/GovernmentReport.pressed.connect(show_government)
    $CanvasLayer/AdvisorPanel/ApplyGovernment.pressed.connect(apply_government)
    $CanvasLayer/AdvisorPanel/StartRevolution.pressed.connect(start_revolution)
    $CanvasLayer/ForeignReport.pressed.connect(show_diplomacy)
    $CanvasLayer/AdvisorPanel/DeclareWar.pressed.connect(declare_war)
    $CanvasLayer/AdvisorPanel/SignPeace.pressed.connect(sign_peace)
    $CanvasLayer/AdvisorPanel/GrantPassage.pressed.connect(grant_passage)
    $CanvasLayer/AdvisorPanel/AcceptTrade.pressed.connect(func(): respond_to_trade("accept"))
    $CanvasLayer/AdvisorPanel/DeclineTrade.pressed.connect(func(): respond_to_trade("decline"))
    $CanvasLayer/RunCommand.pressed.connect(run_command)
    $CanvasLayer/InspectBiq.pressed.connect(func(): status.text = game.inspect_biq(command_input.text))
    $CanvasLayer/InspectPythonSave.pressed.connect(func(): status.text = game.inspect_python_save(command_input.text))
    $CanvasLayer/CommandInput.text_submitted.connect(func(_text: String): run_command())
    $CanvasLayer/AdvisorPanel/Close.pressed.connect(func(): native_interface.visible = false)
    if OS.get_cmdline_user_args().has("--production-screenshot"):
        show_production()
        await get_tree().create_timer(0.5).timeout
        get_viewport().get_texture().get_image().save_png("/tmp/openciv3-production.png")
        get_tree().quit()
    $CanvasLayer/SaveGame.pressed.connect(func(): status.text = game.save_game("user://openciv3-native.c7native"))
    $CanvasLayer/LoadGame.pressed.connect(func():
        selected_city = 0
        selected_resident = 0
        status.text = game.load_game("user://openciv3-native.c7native")
    )
    if OS.get_cmdline_user_args().has("--save"):
        status.text = game.command("produce " + str(selected_city) + " Warrior")
        status.text = game.save_game("user://openciv3-native.c7native")
    if OS.get_cmdline_user_args().has("--load"):
        status.text = game.load_game("user://openciv3-native.c7native")
    if OS.get_cmdline_user_args().has("--advisors"):
        show_advisor("research")
        show_advisor("economy")
        show_advisor("victory")
    if OS.get_cmdline_user_args().has("--rng-phases"):
        for round in range(10):
            print("HUMAN " + str(round) + " " + game.debug_autoplay_human())
            if round in [0, 3]:
                for line in game.debug_units().split("\n"):
                    if line.contains(" Worker ") or line.contains("jobcost="):
                        print(line)
            for phase in range(8):
                print("PHASE " + str(round) + " " + str(phase) + " " + game.debug_advance_phase())
                if round in [0, 3] and phase in [0, 1, 2]:
                    for line in game.debug_units().split("\n"):
                        if line.begins_with("rng_words=") or line.begins_with("clone_"):
                            print(line)
                if round in [0, 3] and phase in [3, 4]:
                    print(game.command("plans"))
                    for line in game.debug_open_sites().split("\n"):
                        if line.contains("legal="):
                            print(line)
                    for line in game.debug_units().split("\n"):
                        if line.begins_with("city=") or line.begins_with("camps=") or line.begins_with("shuffled=") or line.begins_with("rng_") or line.begins_with("clone_") or line.contains(" Worker ") or line.contains("jobcost=") or line.contains("owner=0"):
                            print(line)
    if OS.get_cmdline_user_args().has("--clean-rng-phases"):
        for round in range(4):
            print("HUMAN " + str(round) + " " + game.debug_autoplay_human())
            for phase in range(8):
                print("PHASE " + str(round) + " " + str(phase) + " " + game.debug_advance_phase())
    if OS.get_cmdline_user_args().has("--initial-debug"):
        print(game.debug_units())
    if OS.get_cmdline_user_args().has("--one-turn"):
        print("BEFORE")
        print(game.debug_units())
        print("AFTER")
        print(game.auto_play(1))
        print(game.command("units"))
        print(game.command("plans"))
        print(game.debug_units())
    if OS.get_cmdline_user_args().has("--parity3"):
        game.auto_play(3)
        print(game.debug_units())
    if OS.get_cmdline_user_args().has("--production-debug"):
        game.auto_play(4)
        print(game.debug_open_sites())
    if OS.get_cmdline_user_args().has("--spawn-debug"):
        game.auto_play(3)
        print(game.debug_spawn())
    if OS.get_cmdline_user_args().has("--parity4"):
        game.auto_play(4)
        print(game.debug_units())
    if OS.get_cmdline_user_args().has("--parity2"):
        print(game.auto_play(1))
        print(game.auto_play(1))
        print(game.debug_units())
    if OS.get_cmdline_user_args().has("--parity30"):
        print(game.auto_play(30))
        print(game.debug_units())
    if OS.get_cmdline_user_args().has("--parity40"):
        print(auto_without_interaction(40))
        print(game.debug_units())
    if OS.get_cmdline_user_args().has("--parity20"):
        print(game.auto_play(20))
        print(game.command("victory"))
        print(game.debug_units())
    if OS.get_cmdline_user_args().has("--parity10"):
        print(game.auto_play(10))
        print(game.command("victory"))
        print(game.debug_open_sites())
        print(game.debug_units())
    if OS.get_cmdline_user_args().has("--campaign150"):
        status.text = auto_without_interaction(150)
        print(status.text)
        print(game.command("victory"))
    if OS.get_cmdline_user_args().has("--century"):
        status.text = auto_without_interaction(100)
        print(status.text)
        print(game.command("victory"))
    if OS.get_cmdline_user_args().has("--campaign"):
        status.text = game.command("produce " + str(selected_city) + " Warrior")
        status.text = auto_without_interaction(50)
        print(status.text)
        print(game.command("victory"))
    if OS.get_cmdline_user_args().has("--queue"):
        turns_remaining = 2
    if OS.get_cmdline_user_args().has("--autoplay"):
        status.text = game.auto_play(10)
    if OS.get_cmdline_user_args().has("--roundtrip"):
        status.text = game.command("produce " + str(selected_city) + " Warrior")
        status.text = game.auto_play(10)
        status.text = game.save_game("user://openciv3-native.c7native")
        status.text = game.auto_play(10)
        status.text = game.load_game("user://openciv3-native.c7native")
    if OS.get_cmdline_user_args().has("--mouse"):
        var event = InputEventMouseButton.new()
        event.button_index = MOUSE_BUTTON_LEFT
        event.position = Vector2(400, 300)
        event.pressed = true
        Input.parse_input_event(event)
    if OS.get_cmdline_user_args().has("--map-message"):
        game.map_clicked(49, 49, 1)
        game.map_clicked(50, 50, 2)
    if OS.get_cmdline_user_args().has("--mouse-move"):
        for button in [MOUSE_BUTTON_LEFT, MOUSE_BUTTON_RIGHT]:
            var event = InputEventMouseButton.new()
            event.button_index = button
            event.position = Vector2(400, 300) if button == MOUSE_BUTTON_LEFT else Vector2(416, 348)
            event.pressed = true
            Input.parse_input_event(event)
    if OS.get_cmdline_user_args().has("--skip"):
        status.text = game.command("select 1")
        status.text = game.command("skip")
        print(game.debug_units())
    if OS.get_cmdline_user_args().has("--command"):
        command_input.text = "produce 0 Warrior"
        run_command()
    if OS.get_cmdline_user_args().has("--deity"):
        status.text = game.start_with_options("Rome", "Deity")
    if OS.get_cmdline_user_args().has("--china-roundtrip"):
        status.text = game.start_civilization("China")
        status.text = game.save_game("user://openciv3-native.c7native")
        status.text = game.load_game("user://openciv3-native.c7native")
        print(game.command("victory"))
    if OS.get_cmdline_user_args().has("--china"):
        status.text = game.start_civilization("China")
        print(game.command("victory"))
    if OS.get_cmdline_user_args().has("--python-load"):
        print(game.load_game("/tmp/openciv3-python.c7py"))
        print(game.load_game("/tmp/openciv3-python-cities.c7py"))
        print(game.load_game("/tmp/openciv3-python-diplomacy.c7py"))
        print(game.command("contacts"))
        print(game.load_game("/tmp/openciv3-python-plans.c7py"))
        print(game.command("plans"))
        print(game.load_game("/tmp/openciv3-python-missions.c7py"))
        print(game.load_game("/tmp/openciv3-python-biq.c7py"))
        print(game.load_game("/tmp/openciv3-python-v24-biq.c7py"))
        print(game.debug_units())
        for version in [1, 5, 13, 18, 19, 22]:
            print(game.load_game("/tmp/openciv3-python-v%s.c7py" % version))
        for version in range(23, 30):
            print(game.load_game("/tmp/openciv3-python-v%s.c7py" % version))
        print(game.load_game("/tmp/openciv3-python-v30.c7py"))
        print(game.load_game("/tmp/openciv3-python-v31.c7py"))
        print(game.load_game("/tmp/openciv3-python-v32.c7py"))
        print(game.load_game("/tmp/openciv3-python-v33.c7py"))
        print(game.load_game("/tmp/openciv3-python-v34.c7py"))
        print(game.load_game("/tmp/openciv3-python-v35.c7py"))
        print(game.load_game("/tmp/openciv3-python-v36.c7py"))
        print(game.auto_play(1))
        print(game.debug_units())
    if OS.get_cmdline_user_args().has("--python-save"):
        command_input.text = "/tmp/openciv3-python.c7py"
        $CanvasLayer/InspectPythonSave.pressed.emit()
        print(status.text)
    if OS.get_cmdline_user_args().has("--biq-codec"):
        var header = PackedByteArray()
        header.resize(736)
        header.encode_u8(0, 66)
        header.encode_u8(1, 73)
        header.encode_u8(2, 67)
        header.encode_u8(3, 88)
        header.encode_u8(4, 86)
        header.encode_u8(5, 69)
        header.encode_u8(6, 82)
        header.encode_u8(7, 35)
        header.encode_u32(24, 12)
        header.append_array("TEST".to_utf8_buffer())
        header.append_array(PackedByteArray([1, 0, 0, 0, 4, 0, 0, 0, 7, 8, 9, 10]))
        var file = FileAccess.open("/tmp/openciv3-native-test.biq", FileAccess.WRITE)
        file.store_buffer(header)
        file.close()
        status.text = game.inspect_biq("/tmp/openciv3-native-test.biq")
        print(status.text)
        var map_file = FileAccess.open("/tmp/openciv3-native-map.biq", FileAccess.WRITE)
        map_file.store_buffer(header)
        map_file.store_string("WMAP")
        map_file.store_32(1)
        var record = PackedByteArray()
        record.resize(176)
        record.encode_u32(0, 172)
        record.encode_u32(4, 1)
        record.encode_u32(36, 60)
        record.encode_u32(16, 60)
        record.encode_u32(20, 7)
        record.encode_u32(24, 4)
        map_file.store_buffer(record)
        map_file.close()
        print(game.inspect_biq("/tmp/openciv3-native-map.biq"))
        map_file = FileAccess.open("/tmp/openciv3-native-map.biq", FileAccess.WRITE)
        map_file.store_buffer(header)
        map_file.store_string("WMAP")
        map_file.store_32(1)
        map_file.store_buffer(record)
        map_file.store_string("TILE")
        map_file.store_32(1800)
        var tile = PackedByteArray()
        tile.resize(49)
        tile.encode_u32(0, 45)
        tile.encode_u8(38, 17)
        for index in range(1800):
            map_file.store_buffer(tile)
        map_file.store_string("SLOC")
        map_file.store_32(4)
        for point in [Vector2i(0, 0), Vector2i(2, 0), Vector2i(0, 2), Vector2i(2, 2)]:
            var start = PackedByteArray()
            start.resize(20)
            start.encode_u32(0, 16)
            start.encode_s32(8, -1)
            start.encode_s32(12, point.x)
            start.encode_s32(16, point.y)
            map_file.store_buffer(start)
        map_file.store_string("RACE")
        map_file.store_32(2)
        for civ_name in ["Barbarians", "Rome"]:
            var city_names = ["Roma", "Ostia", "Antium"] if civ_name == "Rome" else []
            var shift = city_names.size() * 24
            var attributes = 2300 + shift
            var civilization = PackedByteArray()
            civilization.resize(2376 + shift)
            civilization.encode_u32(0, 2372 + shift)
            civilization.encode_s32(4, city_names.size())
            for city_index in range(city_names.size()):
                for index in range(city_names[city_index].length()):
                    civilization.encode_u8(8 + city_index * 24 + index, city_names[city_index].unicode_at(index))
            for index in range(civ_name.length()):
                civilization.encode_u8(140 + shift + index, civ_name.unicode_at(index))
            for offset in [36, 40, 44, 48, 72]:
                civilization.encode_s32(attributes + offset, -1)
            if civ_name == "Rome":
                civilization.encode_s32(attributes + 12, 4)
                civilization.encode_u8(attributes + 52, 3)
                civilization.encode_s32(attributes + 36, 0)
            map_file.store_buffer(civilization)
        map_file.store_string("DIFF")
        map_file.store_32(1)
        var difficulty = PackedByteArray()
        difficulty.resize(128)
        difficulty.encode_u32(0, 124)
        for index in range(9):
            difficulty.encode_u8(4 + index, "Chieftain".unicode_at(index))
        var difficulty_value = 2
        for offset in range(68, 124, 4):
            difficulty.encode_s32(offset, difficulty_value)
            difficulty_value += 1
        map_file.store_buffer(difficulty)
        map_file.store_string("GOVT")
        map_file.store_32(1)
        var government = PackedByteArray()
        government.resize(488)
        government.encode_u32(0, 484)
        for index in range(9):
            government.encode_u8(28 + index, "Despotism".unicode_at(index))
        var titles = ["King", "Queen", "Emperor", "Empress", "Lord", "Lady", "Chief", "Chieftess"]
        for index in range(titles.size()):
            var offset = 124 + int(index / 2) * 64 + (index % 2) * 32
            for character in range(titles[index].length()):
                government.encode_u8(offset + character, titles[index].unicode_at(character))
        government.encode_s32(396, 1)
        government.encode_s32(400, 1)
        government.encode_s32(404, 7)
        government.encode_s32(408, 9)
        var government_values = [1, 0, 1, 0, 1, 1, 2, -1, 0, 0, 3, 4, 5, 6, 2, -1, 9, 7, 0, 0, 10, 11, 12, 13, 14, 15, 0, 0]
        var government_index = 0
        for offset in [4, 8, 12, 16, 20, 24, 380, 384, 388, 392, 412, 416, 420, 424, 428, 432, 436, 440, 444, 448, 456, 460, 464, 468, 472, 476, 480, 484]:
            government.encode_s32(offset, government_values[government_index])
            government_index += 1
        map_file.store_buffer(government)
        map_file.store_string("EXPR")
        map_file.store_32(1)
        var experience = PackedByteArray()
        experience.resize(44)
        experience.encode_u32(0, 40)
        for index in range(7):
            experience.encode_u8(4 + index, "Regular".unicode_at(index))
        experience.encode_s32(36, 4)
        experience.encode_s32(40, 2)
        map_file.store_buffer(experience)
        map_file.store_string("CTZN")
        map_file.store_32(1)
        var citizen = PackedByteArray()
        citizen.resize(128)
        citizen.encode_u32(0, 124)
        citizen.encode_s32(4, 1)
        for index in range(7):
            citizen.encode_u8(8 + index, "Laborer".unicode_at(index))
        var citizen_values = [-1, 1, 2, 3, 4, 5]
        var citizen_index = 0
        for offset in [104, 108, 112, 116, 120, 124]:
            citizen.encode_s32(offset, citizen_values[citizen_index])
            citizen_index += 1
        map_file.store_buffer(citizen)
        map_file.store_string("PRTO")
        map_file.store_32(2)
        for prototype_rules in [["Settler", 30, 0, 0, 1, -1, -1, 0, 0, 0, 0, 0, 0, -1, -1, -1, 0, 0, 1, 0, 0, -1], ["Warrior", 7, 3, 2, 2, 0, -1, 1, 4, 1, 1, 1, 0, 0, -1, -1, 1, 0, 0, 1, 2, 3]]:
            var prototype_name = prototype_rules[0]
            var shift = 4 if prototype_name == "Warrior" else 0
            var tail = 238 + shift
            var prototype = PackedByteArray()
            prototype.resize(259 + shift)
            prototype.encode_u32(0, 255 + shift)
            for index in range(prototype_name.length()):
                prototype.encode_u8(8 + index, prototype_name.unicode_at(index))
            var value_index = 0
            for offset in [84, 88, 96, 112, 116, 120, 164, 72, 76, 136, 140, 156, 124, 128, 132, 4, 80, 104, 100, 108, 160]:
                prototype.encode_s32(offset, prototype_rules[value_index + 1])
                value_index += 1
            prototype.encode_u64(168, 4194304 if prototype_name == "Settler" else 2048)
            prototype.encode_s32(206, 1)
            prototype.encode_s32(226, -1)
            prototype.encode_float(tail + 9, 2.5 if prototype_name == "Warrior" else 1.5)
            if prototype_name == "Warrior":
                prototype.encode_u8(tail + 8, 1)
                prototype.encode_s32(tail + 17, 4)
                prototype.encode_s32(234, 1)
                prototype.encode_s32(238, 0)
            map_file.store_buffer(prototype)
        map_file.store_string("BLDG")
        map_file.store_32(1)
        var building = PackedByteArray()
        building.resize(272)
        building.encode_u32(0, 268)
        for index in range(8):
            building.encode_u8(68 + index, "Barracks".unicode_at(index))
        var building_values = [-1, 9, 2, 5, 6, 7, 8, 1, 0, -1, 0, 0, -1]
        var building_index = 0
        for offset in [144, 148, 152, 156, 160, 164, 168, 172, 220, 224, 212, 228, 232]:
            building.encode_s32(offset, building_values[building_index])
            building_index += 1
        building.encode_u64(236, 6)
        var building_extra = [1, 0, 0, 1, 2, 0, 0, 0, 0, 0, 1, 2, 0, 0, 3, 1, 4]
        var extra_index = 0
        for offset in [132, 136, 140, 176, 180, 184, 188, 192, 196, 200, 204, 208, 216, 252, 256, 264, 268]:
            building.encode_s32(offset, building_extra[extra_index])
            extra_index += 1
        map_file.store_buffer(building)
        map_file.store_string("TERR")
        map_file.store_32(2)
        for terrain_rules in [["Ocean", 0, 0, 0, 0, 1, 1, 0, 1, 0, 0, 1, 0, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0], ["Grassland", 2, 1, 2, 25, 1, 3, 2, 1, 1, 1, 0, 0, 1, 1, 1, 1, 1, 4, 3, 2, 3, 2, 1, 1, 50, 0, 0]]:
            var terrain_name = terrain_rules[0]
            var terrain = PackedByteArray()
            terrain.resize(233)
            terrain.encode_u32(0, 229)
            for index in range(terrain_name.length()):
                terrain.encode_u8(8 + index, terrain_name.unicode_at(index))
            var terrain_index = 0
            for offset in [72, 76, 80, 84, 88, 92, 96, 100]:
                terrain.encode_s32(offset, terrain_rules[terrain_index + 1])
                terrain_index += 1
            for offset in range(112, 120):
                terrain.encode_u8(offset, terrain_rules[terrain_index + 1])
                terrain_index += 1
            terrain.encode_u8(124, terrain_rules[terrain_index + 1])
            terrain_index += 1
            for offset in [125, 129, 133, 137, 141, 145, 149, 153, 225, 229]:
                terrain.encode_s32(offset, terrain_rules[terrain_index + 1])
                terrain_index += 1
            map_file.store_buffer(terrain)
        map_file.store_string("GOOD")
        map_file.store_32(1)
        var resource = PackedByteArray()
        resource.resize(92)
        resource.encode_u32(0, 88)
        for index in range(6):
            resource.encode_u8(4 + index, "Cattle".unicode_at(index))
        resource.encode_s32(76, -1)
        resource.encode_s32(80, 1)
        resource.encode_s32(84, 2)
        resource.encode_s32(88, 3)
        map_file.store_buffer(resource)
        map_file.store_string("RULE")
        map_file.store_32(1)
        var rule = PackedByteArray()
        rule.resize(300)
        rule.encode_u32(0, 296)
        var rule_values = [0, 0, 0, 1, 2, 3, 4, 50, 1, 10, 4, 2, 0, 0, 0, 50, 25, -1, 5, 5, 75, 2, 25, 20, 0, -1, 3, 0, 0, 5, 50, 100, 150, 6, 12, 50, 10, 1, 100, 20, 40, 4, 0, 2]
        var rule_index = 0
        for offset in [104, 108, 112, 116, 120, 124, 128, 132, 136, 148, 152, 156, 160, 164, 168, 172, 176, 180, 184, 188, 192, 200, 204, 208, 212, 216, 220, 224, 228, 232, 236, 240, 244, 248, 252, 260, 268, 272, 276, 280, 284, 288, 292, 296]:
            rule.encode_s32(offset, rule_values[rule_index])
            rule_index += 1
        map_file.store_buffer(rule)
        map_file.store_string("GAME")
        map_file.store_32(1)
        var game_options = PackedByteArray()
        game_options.resize(7324)
        game_options.encode_u32(0, 7320)
        game_options.encode_s32(12, 1)
        game_options.encode_s32(16, 1)
        game_options.encode_s32(56, -3000)
        game_options.encode_s32(64, 250)
        game_options.encode_s32(68, 1)
        game_options.encode_s32(96, 1)
        game_options.encode_s32(48, 1)
        game_options.encode_s32(52, 1)
        game_options.encode_u8(7323, 1)
        game_options.encode_s32(5324, 2)
        game_options.encode_s32(6761, 3)
        map_file.store_buffer(game_options)
        map_file.store_string("TECH")
        map_file.store_32(1)
        var technology = PackedByteArray()
        technology.resize(112)
        technology.encode_u32(0, 108)
        for index in range(8):
            technology.encode_u8(4 + index, "Alphabet".unicode_at(index))
        technology.encode_s32(68, 1)
        technology.encode_s32(72, 2)
        technology.encode_s32(76, 3)
        technology.encode_s32(80, 4)
        technology.encode_s32(84, 5)
        for offset in [88, 92, 96, 100]:
            technology.encode_s32(offset, -1)
        map_file.store_buffer(technology)
        map_file.store_string("LEAD")
        map_file.store_32(1)
        var slot = PackedByteArray()
        slot.resize(109)
        slot.encode_u32(0, 105)
        slot.encode_s32(4, 1)
        slot.encode_s32(8, 1)
        slot.encode_s32(52, 1)
        slot.encode_s32(56, 1)
        slot.encode_s32(68, 1)
        slot.encode_s32(84, 50)
        slot.encode_s32(92, 1)
        map_file.store_buffer(slot)
        map_file.store_string("CITY")
        map_file.store_32(1)
        var city = PackedByteArray()
        city.resize(74)
        city.encode_u32(0, 70)
        city.encode_u8(5, 1)
        for index in range(5):
            city.encode_u8(6 + index, "Ostia".unicode_at(index))
        city.encode_s32(30, 2)
        city.encode_s32(34, 1)
        city.encode_s32(46, 1)
        city.encode_s32(50, 1)
        city.encode_s32(54, 20)
        city.encode_s32(58, 20)
        map_file.store_buffer(city)
        map_file.store_string("UNIT")
        map_file.store_32(1)
        var unit = PackedByteArray()
        unit.resize(125)
        unit.encode_u32(0, 121)
        unit.encode_s32(36, 2)
        unit.encode_s32(44, 1)
        unit.encode_s32(48, 1)
        unit.encode_s32(56, 20)
        unit.encode_s32(60, 20)
        map_file.store_buffer(unit)
        map_file.close()
        print(game.load_biq("/tmp/openciv3-native-map.biq"))
        print(game.debug_units())
        print(game.command("research"))
        print(game.command("victory"))
        print(game.command("select 1"))
        print(game.command("found Rome"))
        print(game.auto_play(1))
        print(game.save_game("/tmp/openciv3-biq.c7native"))
        print(game.load_game("/tmp/openciv3-biq.c7native"))
        print(game.debug_units())
    if OS.get_cmdline_user_args().has("--contacts"):
        show_advisor("contacts")
    if OS.get_cmdline_user_args().has("--expire-passage"):
        print(game.debug_expire_passage())
    if OS.get_cmdline_user_args().has("--recurring-deal"):
        print(game.debug_recurring_deal())
    if OS.get_cmdline_user_args().has("--trade-roundtrip"):
        status.text = game.auto_play(60)
        print(status.text)
        if status.text.contains(" proposed a trade; respond"):
            print(game.save_game("user://openciv3-native.c7native"))
            print(game.load_game("user://openciv3-native.c7native"))
            respond_to_trade("decline")
            print(status.text)
        game.start_campaign()
        status.text = game.auto_play(60)
        if status.text.contains(" proposed a trade; respond"):
            game.save_game("user://openciv3-native.c7native")
            game.load_game("user://openciv3-native.c7native")
            respond_to_trade("accept")
            print(status.text)
    if OS.get_cmdline_user_args().has("--trade-options"):
        status.text = game.auto_play(60)
        print(status.text)
        if status.text.contains(" proposed a trade; respond"):
            show_trade_offer()
            respond_to_trade("decline")
            print(status.text)
        game.start_campaign()
        status.text = game.auto_play(60)
        if status.text.contains(" proposed a trade; respond"):
            respond_to_trade("accept")
            print(status.text)
            print(game.command("economy"))
    if OS.get_cmdline_user_args().has("--diplomacy-options"):
        print(game.debug_establish_contact())
        show_diplomacy()
        print(advisor_report.text)
        print("Contact options: " + str($CanvasLayer/AdvisorPanel/ContactOptions.item_count))
        if $CanvasLayer/AdvisorPanel/ContactOptions.item_count > 0:
            $CanvasLayer/AdvisorPanel/ContactOptions.select(0)
            declare_war()
            print(game.debug_war_refusal())
            print(status.text)
            print(advisor_report.text)
            print(game.command("war China"))
            print(game.debug_war_refusal())
            print(game.command("peace China"))
            auto_without_interaction(8)
            sign_peace()
            print(status.text)
            print(advisor_report.text)
            print(game.command("peace China"))
            print(game.debug_unlock_passage())
            grant_passage()
            print(status.text)
            print(advisor_report.text)
            print(game.command("passage China"))
    if OS.get_cmdline_user_args().has("--government"):
        show_advisor("government")
    if OS.get_cmdline_user_args().has("--government-options"):
        var unlocked = game.debug_unlock_government()
        show_government()
        print(advisor_report.text)
        print("Government options: " + str($CanvasLayer/AdvisorPanel/GovernmentOptions.item_count))
        start_revolution()
        print(status.text)
        print(game.command("government"))
        game.debug_finish_anarchy()
        show_government()
        var options = $CanvasLayer/AdvisorPanel/GovernmentOptions
        for index in range(options.item_count):
            if options.get_item_text(index) == unlocked:
                options.select(index)
        apply_government()
        print(game.command("government"))
    if OS.get_cmdline_user_args().has("--units"):
        show_advisor("units")
    if OS.get_cmdline_user_args().has("--combat"):
        status.text = game.auto_play(10)
        status.text = game.command("select 11")
        print(game.debug_move_barbarian(50, 50))
        status.text = game.command("attack 50 50")
        print(status.text)
        print(game.debug_units())
        print(game.command("units"))
    if OS.get_cmdline_user_args().has("--fortify"):
        status.text = game.command("select 1")
        status.text = game.command("fortify")
        print(game.debug_units())
    if OS.get_cmdline_user_args().has("--help"):
        show_advisor("help")
    if OS.get_cmdline_user_args().has("--key-end"):
        var event = InputEventKey.new()
        event.keycode = KEY_E
        event.pressed = true
        Input.parse_input_event(event)
    if OS.get_cmdline_user_args().has("--end"):
        status.text = game.command("end")
    if OS.get_cmdline_user_args().has("--worker-trace"):
        for turn in range(10):
            game.auto_play(1)
            print("WORKER TRACE TURN " + str(turn + 1))
            if turn == 9:
                print(game.debug_units())
            for line in game.debug_units().split("\n"):
                if line.contains(" Worker ") or line.contains("worktile="):
                    print(line)
    if OS.get_cmdline_user_args().has("--worker-options"):
        status.text = game.command("select 1")
        status.text = game.command("move 50 50")
        status.text = game.command("end")
        status.text = game.command("select 1")
        show_worker_jobs()
        $CanvasLayer/AdvisorPanel/WorkerJobs.select(1)
        apply_worker_job()
        print(status.text)
    if OS.get_cmdline_user_args().has("--work"):
        status.text = game.command("select 1")
        status.text = game.command("move 50 50")
        status.text = game.command("end")
        print(status.text)
        status.text = game.command("select 1")
        status.text = game.command("work Road")
        print(game.command("units"))
        show_advisor("work")
    if OS.get_cmdline_user_args().has("--economy-options"):
        show_economy()
        $CanvasLayer/AdvisorPanel/ScienceRate.value = 8
        $CanvasLayer/AdvisorPanel/LuxuryRate.value = 1
        apply_economy()
        print(status.text)
    if OS.get_cmdline_user_args().has("--economy"):
        status.text = game.command("economy 8 1")
        show_advisor("economy")
    if OS.get_cmdline_user_args().has("--barracks"):
        status.text = game.command("produce " + str(selected_city) + " Barracks")
    if OS.get_cmdline_user_args().has("--wealth"):
        status.text = game.command("produce " + str(selected_city) + " Wealth")
    if OS.get_cmdline_user_args().has("--settler"):
        status.text = game.command("produce " + str(selected_city) + " Settler")
        show_advisor("produce 0")
    if OS.get_cmdline_user_args().has("--produce"):
        status.text = game.command("produce " + str(selected_city) + " Warrior")
    if OS.get_cmdline_user_args().has("--city-selection"):
        auto_without_interaction(40)
        show_production()
        var cities = $CanvasLayer/AdvisorPanel/CitySelector
        for index in range(cities.item_count):
            if cities.get_item_id(index) == 4:
                select_production_city(index)
        print(advisor_report.text)
        $CanvasLayer/AdvisorPanel/ProductionOptions.select(1)
        apply_production()
        print(game.command("cities"))
        $CanvasLayer/NewGame.pressed.emit()
        show_production()
        print(advisor_report.text)
    if OS.get_cmdline_user_args().has("--citizen-options"):
        auto_without_interaction(10)
        show_production()
        select_resident(1)
        $CanvasLayer/AdvisorPanel/CitizenOptions.select(1)
        print("Selected resident: " + str(selected_resident) + " count " + str($CanvasLayer/AdvisorPanel/ResidentOptions.item_count))
        print(game.command("citizens 0 0"))
        apply_citizen()
        print(status.text)
        for line in game.debug_units().split("\n"):
            if line.begins_with("worktile="):
                print(line)
    if OS.get_cmdline_user_args().has("--hurry-options"):
        auto_without_interaction(40)
        game.command("produce " + str(selected_city) + " Barracks")
        selected_resident = 4
        show_production()
        print(advisor_report.text)
        hurry_production()
        print("Clamped resident: " + str(selected_resident))
        print(status.text)
        print(game.command("cities"))
    if OS.get_cmdline_user_args().has("--production-options"):
        show_production()
        $CanvasLayer/AdvisorPanel/ProductionOptions.select(3)
        apply_production()
        print(status.text)
    if OS.get_cmdline_user_args().has("--research"):
        status.text = game.command("research Masonry")
    if OS.get_cmdline_user_args().has("--research-options"):
        show_research()
        $CanvasLayer/AdvisorPanel/ResearchOptions.select(1)
        apply_research()
        print(status.text)
    if OS.get_cmdline_user_args().has("--move"):
        status.text = game.command("select 1")
        status.text = game.command("move 50 50")
    if OS.get_cmdline_user_args().has("--wheel"):
        var event = InputEventMouseButton.new()
        event.button_index = MOUSE_BUTTON_WHEEL_UP
        event.position = Vector2(400, 300)
        event.pressed = true
        Input.parse_input_event(event)
    if OS.get_cmdline_user_args().has("--camera"):
        game.get_node("Map").zoom_by(1.5)
        game.get_node("Map").pan_by(Vector2(40, 20))
        status.text = game.command("produce " + str(selected_city) + " Barracks")
    if OS.get_cmdline_user_args().has("--menu-smoke"):
        $CanvasLayer/MainMenu/StartMenu.pressed.emit()
        print(status.text)
    if OS.get_cmdline_user_args().has("--select"):
        game.map_clicked(54, 52, 1)
        print("FIRST_SELECTION " + game.unit_interface())
        game.map_clicked(54, 52, 1)
        print("SECOND_SELECTION " + game.unit_interface())
        status.text = game.next_unit()
        print("NEXT_SELECTION " + game.unit_interface())
        status.text = game.wait_unit()
        print("WAIT_SELECTION " + game.unit_interface())
        center_selected_unit()
        game.map_clicked(53, 53, 2)
        print("AFTER_MOVE " + game.unit_interface())
    if OS.get_cmdline_user_args().has("--stack-select"):
        auto_without_interaction(10)
        game.map_clicked(54, 52, 1)
        game.map_clicked(56, 52, 2)
        print(game.command("units"))
        game.map_clicked(56, 52, 1)
        print("FIRST_STACK_SELECTION " + game.unit_interface())
        game.map_clicked(56, 52, 1)
        print("SECOND_STACK_SELECTION " + game.unit_interface())
    if OS.get_cmdline_user_args().has("--production-menu"):
        show_production()
        var city_data = JSON.parse_string(game.city_interface(selected_city))
        print("PRODUCTION_CHOICES " + str(city_data.production_choices.size()))
        native_interface.show_production_menu(city_data)
        native_interface.get_node("ProductionMenu/Choices/Rows").get_child(0).pressed.emit()
        print("UNIT_CHOICE " + game.city_interface(selected_city))
        city_data = JSON.parse_string(game.city_interface(selected_city))
        native_interface.show_production_menu(city_data)
        native_interface.get_node("ProductionMenu/Choices/Rows").get_child(4).pressed.emit()
        print("BUILDING_CHOICE " + game.city_interface(selected_city))
        city_data = JSON.parse_string(game.city_interface(selected_city))
        native_interface.show_production_menu(city_data)
        native_interface.get_node("ProductionMenu/Choices/Rows").get_child(5).pressed.emit()
        print("WEALTH_CHOICE " + game.city_interface(selected_city))
        city_data = JSON.parse_string(game.city_interface(selected_city))
        native_interface.show_production_menu(city_data)
    if OS.get_cmdline_user_args().has("--screenshot"):
        if OS.get_cmdline_user_args().has("--economy"):
            show_economy()
        if OS.get_cmdline_user_args().has("--production-screenshot") or OS.get_cmdline_user_args().has("--produce"):
            show_production()
        if OS.get_cmdline_user_args().has("--research-options"):
            show_research()
        if OS.get_cmdline_user_args().has("--diplomacy-options"):
            print(game.debug_establish_contact())
            show_diplomacy()
        if OS.get_cmdline_user_args().has("--negotiation"):
            native_interface.show_negotiation()
        if OS.get_cmdline_user_args().has("--input-smoke") or OS.get_cmdline_user_args().has("--city-sprite-smoke"):
            var click = InputEventMouseButton.new()
            click.button_index = MOUSE_BUTTON_LEFT
            click.position = Vector2(600, 320) if OS.get_cmdline_user_args().has("--city-sprite-smoke") else Vector2(576, 384)
            click.double_click = true
            click.pressed = true
            Input.parse_input_event(click)
        if OS.get_cmdline_user_args().has("--drag-smoke"):
            var press = InputEventMouseButton.new()
            press.button_index = MOUSE_BUTTON_LEFT
            press.position = Vector2(400, 300)
            press.pressed = true
            Input.parse_input_event(press)
            var motion = InputEventMouseMotion.new()
            motion.position = Vector2(560, 380)
            Input.parse_input_event(motion)
            var release = InputEventMouseButton.new()
            release.button_index = MOUSE_BUTTON_LEFT
            release.position = Vector2(560, 380)
            release.pressed = false
            Input.parse_input_event(release)
        await get_tree().create_timer(0.5).timeout
        get_viewport().get_texture().get_image().save_png("/tmp/openciv3-native.png")
        get_tree().quit()
    if OS.get_cmdline_user_args().has("--menu-load"):
        $CanvasLayer/MainMenu/LoadMenu.pressed.emit()
        print(status.text)
    if OS.get_cmdline_user_args().has("--zoom"):
        game.get_node("Map").zoom_by(1.5)
        game.get_node("Map").pan_by(Vector2(40, 20))
