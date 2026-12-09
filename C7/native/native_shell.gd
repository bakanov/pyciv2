extends Node

const TRANSPORT_PANEL = preload("res://native/transport_panel.gd")
const UNIT_STATUS_SCENE = preload("res://UIElements/GameStatus/game_status.tscn")
const TURN_REMINDER_INTERVAL_MS := 4500
const CITY_DOUBLE_CLICK_GRACE := 0.4

const CAMPAIGN_CIVILIZATIONS = ["Rome", "China", "Carthage", "Korea"]
const CAMPAIGN_DIFFICULTIES = ["Chieftain", "Warlord", "Regent", "Monarch", "Emperor", "Deity"]
const SAVE_PICKER_SETTINGS = "user://save-pickers.cfg"
const MEDIA_SETTINGS = "user://classic-media.cfg"
const PREFERENCES_FILE = "user://shared-preferences.cfg"
const PREFERENCES = preload("res://native/preferences.gd")
const CAMPAIGN_AUTOSAVES = preload("res://native/campaign_autosaves.gd")
const REPORT_KEYS = {
    KEY_F2: "trade", KEY_F3: "military", KEY_F4: "foreign", KEY_F5: "culture",
    KEY_F7: "wonders", KEY_F11: "demographics",
}
const UNIT_STEP_KEYS = {
    KEY_KP_8: Vector2i(0, -2), KEY_UP: Vector2i(0, -2),
    KEY_KP_9: Vector2i(1, -1), KEY_PAGEUP: Vector2i(1, -1),
    KEY_KP_6: Vector2i(2, 0), KEY_RIGHT: Vector2i(2, 0),
    KEY_KP_3: Vector2i(1, 1), KEY_PAGEDOWN: Vector2i(1, 1),
    KEY_KP_2: Vector2i(0, 2), KEY_DOWN: Vector2i(0, 2),
    KEY_KP_1: Vector2i(-1, 1), KEY_END: Vector2i(-1, 1),
    KEY_KP_4: Vector2i(-2, 0), KEY_LEFT: Vector2i(-2, 0),
    KEY_KP_7: Vector2i(-1, -1), KEY_HOME: Vector2i(-1, -1),
}

@onready var status: Label = $CanvasLayer/Status
@onready var advisor_panel: Panel = $CanvasLayer/AdvisorPanel
@onready var advisor_report: RichTextLabel = $CanvasLayer/AdvisorPanel/Report
@onready var command_input: LineEdit = $CanvasLayer/CommandInput

var game: Node
var status_poll = 0.0
var turns_remaining = 0
var selected_city = 0
var selected_resident = 0
var city_feedback := ""
var refreshing_production = false
var native_menu: Node
var native_interface: Control
var map_context: Node
var hud_status: Label
var diplomacy_button: Button
var exchange_button: Button
var trade_advice_button: Button
var trade_dispatch: Button
var trade_dispatch_until := 0
var latest_trade_alert := -1
var acknowledged_trade_alert := -1
var unit_status: Label
var next_turn_button: Button
var transport_panel: PanelContainer
var unit_panel: Control
var hud_atlas: Node
var hud_art: Dictionary = {}
var portrait_prototype := -1
var portrait_unit_id := -1
var portrait: Dictionary = {}
var unit_buttons: Dictionary = {}
var unit_data: Dictionary = {}
var go_to_selection := Vector2i(-1, -1)
var map_click_revision := 0
var worker_buttons: Array[TextureButton] = []
var cobblestone_order_icon: Texture2D
var worker_jobs: Array = []
var worker_order_revision := -1
var save_dialog: FileDialog
var load_dialog: FileDialog
var file_error: AcceptDialog
var leave_dialog: ConfirmationDialog
var quit_after_confirmation := false
var save_directory := "user://"
var latest_save := ""
var classic_media_directory := ""
var preferences := ConfigFile.new()
var experimental_ai := false
var audio_cache: AudioStreamPlayer
var title_music: AudioStreamPlayer
var preview_player: AudioStreamPlayer
var turn_ready_player: AudioStreamPlayer
var next_turn_reminder_at := 0
var audio_catalog: Dictionary = {}
var autosaves: RefCounted
var prepared_turn := -1
var show_map_grid := false
var show_undiscovered_resources := false
var animate_units := true
var hud_notice := ""
var hud_notice_until := 0
var map_order_notice := ""
var map_order_target := Vector2i.ZERO
var active_map_order_notice: Label
var turn_report := ""
var turn_report_unread := false
var turn_report_lines := PackedStringArray()
var turn_dialogs: Array = []
var pending_trade_message := ""
var observer_turns_remaining := 0
var autopilot: Control
var presenting_turn := false
var presented_victory: Dictionary
var foreign_advisor_tab := "treaties"
var research_picture: Dictionary = {}


func hud_button(parent: Control, text: String, action: Callable) -> Button:
    var button = Button.new()
    button.text = text
    button.add_theme_font_size_override("font_size", 11)
    button.add_theme_color_override("font_color", Color.WHITE)
    parent.add_child(button)
    button.pressed.connect(action)
    return button


func hud_texture(spec: Dictionary) -> Texture2D:
    if spec.is_empty():
        return null
    var bounds: Array = spec.get("crop_region", [0, 0, 0, 0])
    var crop := Rect2(bounds[0], bounds[1], bounds[2], bounds[3])
    return hud_atlas.load_masked(spec.path, spec.alpha, crop)


func unit_action(parent: Control, caption: String, icon: String, action: Callable) -> Button:
    var button := hud_button(parent, caption, action)
    button.tooltip_text = caption
    if not icon.is_empty():
        button.icon = hud_texture(hud_art.get("ui", {}).get("unit_control", {}).get(icon, {}).get("normal", {}))
        button.add_theme_constant_override("icon_max_width", 22)
    return button


func build_unit_panel(hud: Control) -> void:
    unit_panel = UNIT_STATUS_SCENE.instantiate()
    hud.add_child(unit_panel)
    unit_panel.set_anchors_and_offsets_preset(Control.PRESET_BOTTOM_RIGHT)
    unit_panel.offset_left = -306
    unit_panel.offset_top = -201
    unit_panel.offset_right = -12
    unit_panel.offset_bottom = -64
    var box: Dictionary = hud_art.get("lower_right_infobox", {})
    var turn: Dictionary = box.get("next_turn", {})
    unit_panel.get_node("Frame").texture = hud_texture(box.get("box", {}))
    unit_panel.set_turn_art(hud_texture(turn.get("off", {})), hud_texture(turn.get("on", {})),
        hud_texture(turn.get("blink", {})))
    unit_panel.get_node("Hint").text = "Press E for next turn"
    for label in ["Status", "Hint", "Unit/Text"]:
        unit_panel.get_node(label).add_theme_color_override("font_color", Color("#352717"))
    unit_panel.get_node("NextTurn").pressed.connect(end_turn)
    unit_panel.turn_indicator_flashed.connect(play_turn_ready_reminder)
    unit_panel.get_node("Inspect").pressed.connect(func():
        if int(unit_data.get("selected", -1)) >= 0:
            center_selected_unit()
        elif unit_data.get("observer_ready", false) or (unit_data.get("active", false) and int(unit_data.get("available", 0)) == 0):
            end_turn()
    )


func build_native_hud() -> void:
    hud_atlas = ClassDB.instantiate("SpriteAtlas")
    add_child(hud_atlas)
    var art: Variant = JSON.parse_string(FileAccess.get_file_as_string("res://GameModes/civ3/textures.json"))
    if art is Dictionary:
        hud_art = art
    var hud = Control.new()
    hud.name = "GameHUD"
    hud.mouse_filter = Control.MOUSE_FILTER_IGNORE
    hud.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    $CanvasLayer.add_child(hud)
    var toolbar_panel := PanelContainer.new()
    toolbar_panel.name = "CampaignToolbar"
    toolbar_panel.set_anchors_and_offsets_preset(Control.PRESET_TOP_WIDE)
    toolbar_panel.offset_left = 8
    toolbar_panel.offset_top = 8
    toolbar_panel.offset_right = -8
    toolbar_panel.mouse_filter = Control.MOUSE_FILTER_IGNORE
    var toolbar_style := StyleBoxFlat.new()
    toolbar_style.bg_color = Color(0.06, 0.06, 0.08, 0.92)
    toolbar_style.set_content_margin_all(4)
    toolbar_panel.add_theme_stylebox_override("panel", toolbar_style)
    hud.add_child(toolbar_panel)
    var top := HFlowContainer.new()
    top.alignment = FlowContainer.ALIGNMENT_END
    top.add_theme_constant_override("h_separation", 6)
    top.add_theme_constant_override("v_separation", 4)
    toolbar_panel.add_child(top)
    top.minimum_size_changed.connect(func():
        toolbar_panel.size.y = toolbar_panel.get_combined_minimum_size().y, Object.CONNECT_DEFERRED)
    hud_status = Label.new()
    hud_status.name = "CampaignNotice"
    hud_status.custom_minimum_size.x = 100
    hud_status.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    hud_status.clip_text = true
    hud_status.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    hud_status.mouse_filter = Control.MOUSE_FILTER_PASS
    hud_status.add_theme_font_size_override("font_size", 12)
    hud_status.add_theme_color_override("font_color", Color.WHITE)
    top.add_child(hud_status)
    hud_button(top, "Game Menu", func(): native_interface.show_game_menu())
    hud_button(top, "Map", func(): native_interface.show_map_options())
    hud_button(top, "Palace", func(): native_interface.show_palace())
    hud_button(top, "Victory", show_victory)
    diplomacy_button = hud_button(top, "Diplomacy", show_diplomacy)
    hud_button(top, "Economy", show_economy)
    exchange_button = hud_button(top, "Exchange", func(): native_interface.show_harbor_exchange(-1, "shop", "map"))
    trade_advice_button = hud_button(top, "Trade advisor", func(): native_interface.show_harbor_exchange(-1, "advice", "map"))
    trade_advice_button.name = "OpenTradeAdvice"
    trade_advice_button.hide()
    trade_dispatch = Button.new()
    trade_dispatch.name = "MarketDispatchToast"
    trade_dispatch.alignment = HORIZONTAL_ALIGNMENT_LEFT
    trade_dispatch.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    trade_dispatch.add_theme_font_size_override("font_size", 14)
    var card := StyleBoxFlat.new()
    card.bg_color = Color("#264c46")
    card.border_color = Color("#c4a06b")
    card.set_border_width_all(2)
    card.set_corner_radius_all(4)
    card.set_content_margin_all(9)
    for state in ["normal", "pressed", "hover"]:
        trade_dispatch.add_theme_stylebox_override(state, card)
    for color_name in ["font_color", "font_hover_color", "font_pressed_color"]:
        trade_dispatch.add_theme_color_override(color_name, Color("#fff1d5"))
    hud.add_child(trade_dispatch)
    trade_dispatch.hide()
    trade_dispatch.pressed.connect(func(): native_interface.show_harbor_exchange(-1, "advice", "map"))
    var place_dispatch := func():
        trade_dispatch.position = Vector2(12, toolbar_panel.position.y + toolbar_panel.size.y + 5)
        trade_dispatch.size = Vector2(minf(440, maxf(150, get_viewport().get_visible_rect().size.x - 24)), 0)
    toolbar_panel.resized.connect(place_dispatch, Object.CONNECT_DEFERRED)
    hud.resized.connect(place_dispatch, Object.CONNECT_DEFERRED)
    place_dispatch.call_deferred()
    exchange_button.name = "OpenHarborExchange"
    exchange_button.hide()
    exchange_button.tooltip_text = "Harbor Exchange · Compare market prices, book shipments and review loans (Ctrl+T)"
    hud_button(top, "Save Game", open_save_dialog)
    hud_button(top, "Research", show_research)
    for button: Button in top.get_children().slice(1):
        button.custom_minimum_size.y = 40
    var order_panel := PanelContainer.new()
    order_panel.name = "UnitOrderBar"
    order_panel.set_anchors_and_offsets_preset(Control.PRESET_BOTTOM_WIDE)
    order_panel.grow_vertical = Control.GROW_DIRECTION_BEGIN
    order_panel.offset_left = 8
    order_panel.offset_top = -56
    order_panel.offset_right = -8
    order_panel.offset_bottom = -8
    order_panel.add_theme_stylebox_override("panel", toolbar_style)
    hud.add_child(order_panel)
    var bottom := HBoxContainer.new()
    bottom.add_theme_constant_override("separation", 6)
    order_panel.add_child(bottom)
    var commands := HFlowContainer.new()
    commands.add_theme_constant_override("h_separation", 6)
    commands.add_theme_constant_override("v_separation", 4)
    commands.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    commands.size_flags_vertical = Control.SIZE_SHRINK_CENTER
    bottom.add_child(commands)
    unit_status = Label.new()
    unit_status.text = "Select a unit"
    unit_status.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    unit_status.clip_text = true
    unit_status.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    unit_status.custom_minimum_size.x = 96
    unit_status.add_theme_font_size_override("font_size", 13)
    unit_status.add_theme_color_override("font_color", Color.WHITE)
    commands.add_child(unit_status)
    unit_buttons.found = unit_action(commands, "Found City", "unit_build_city", request_found_city)
    unit_buttons.found.name = "FoundCity"
    unit_buttons.found.tooltip_text = "Name and found a city (B)"
    unit_buttons.work = hud_button(commands, "Worker Orders", open_worker_orders)
    unit_buttons.work.name = "WorkerOrders"
    unit_buttons.work.tooltip_text = "Worker orders · R road · M mine · I irrigate"
    unit_buttons.work.hide()
    unit_buttons.special = hud_button(commands, "Unit Actions", open_special_orders)
    unit_buttons.special.name = "SpecialUnitOrders"
    unit_buttons.special.hide()
    unit_buttons.center = hud_button(commands, "Center", center_selected_unit)
    unit_buttons.goto = unit_action(commands, "Go To", "unit_goto", toggle_go_to)
    unit_buttons.goto.toggle_mode = true
    unit_buttons.goto.tooltip_text = "Toggle the route preview (G)"
    unit_buttons.bombard = unit_action(commands, "Bombard", "unit_bombard", toggle_bombard)
    unit_buttons.bombard.toggle_mode = true
    unit_buttons.bombard.tooltip_text = "Choose a bombardment target (B)"
    unit_buttons.rebase = hud_button(commands, "Rebase", toggle_rebase)
    unit_buttons.rebase.name = "Rebase"
    unit_buttons.rebase.toggle_mode = true
    unit_buttons.rebase.tooltip_text = "Choose an air base (R). Right-click or Esc to cancel."
    unit_buttons.rebase.hide()
    unit_buttons.skip = unit_action(commands, "Skip", "unit_hold", func(): status.text = game.command("skip"))
    unit_buttons.next = hud_button(commands, "Next Unit", select_next_unit.bind(false))
    unit_buttons.wait = unit_action(commands, "Wait", "unit_wait", select_next_unit.bind(true))
    unit_buttons.fortify = unit_action(commands, "Fortify", "unit_fortify", func(): status.text = game.command("fortify"))
    unit_buttons.automate = unit_action(commands, "Automate", "unit_automate", issue_automation.bind("automate"))
    unit_buttons.explore = unit_action(commands, "Explore", "unit_explore", issue_automation.bind("explore"))
    unit_buttons.disband = unit_action(commands, "Disband", "unit_disband", request_disband)
    unit_buttons.disband.name = "DisbandUnit"
    for action: Button in unit_buttons.values():
        action.custom_minimum_size.y = 32
    var next_turn := hud_button(bottom, "Next Turn", end_turn)
    next_turn_button = next_turn
    next_turn.name = "NextTurn"
    next_turn.custom_minimum_size = Vector2(130, 40)
    next_turn.size_flags_vertical = Control.SIZE_SHRINK_END
    next_turn.tooltip_text = "Finish your turn and let the other civilizations play"
    next_turn.add_theme_font_size_override("font_size", 15)
    next_turn.add_theme_color_override("font_color", Color("#271a10"))
    next_turn.add_theme_color_override("font_hover_color", Color("#271a10"))
    next_turn.add_theme_color_override("font_pressed_color", Color("#271a10"))
    next_turn.add_theme_color_override("font_focus_color", Color("#271a10"))
    var turn_style := StyleBoxFlat.new()
    turn_style.bg_color = Color("#d8ad67")
    turn_style.border_color = Color("#f4d595")
    turn_style.set_border_width_all(1)
    turn_style.set_corner_radius_all(6)
    next_turn.add_theme_stylebox_override("normal", turn_style)
    var hover_style := turn_style.duplicate() as StyleBoxFlat
    hover_style.bg_color = Color("#f0ca85")
    next_turn.add_theme_stylebox_override("hover", hover_style)
    var pressed_style := turn_style.duplicate() as StyleBoxFlat
    pressed_style.bg_color = Color("#be8e46")
    next_turn.add_theme_stylebox_override("pressed", pressed_style)
    build_unit_panel(hud)
    transport_panel = TRANSPORT_PANEL.new()
    hud.add_child(transport_panel)
    transport_panel.build(self)
    var minimap := game.find_children("*", "PythonMiniMap", false, false).front() as Control
    order_panel.minimum_size_changed.connect(func():
        order_panel.offset_top = order_panel.offset_bottom - maxf(48.0, order_panel.get_combined_minimum_size().y),
        Object.CONNECT_DEFERRED)
    var position_lower_hud := func():
        var lift := maxf(0.0, order_panel.size.y - 48.0)
        unit_panel.offset_top = -201.0 - lift
        unit_panel.offset_bottom = -64.0 - lift
        transport_panel.offset_top = -339.0 - lift
        transport_panel.offset_bottom = -222.0 - lift
        if minimap != null:
            # The Rust minimap draws a 280px frame, extending 25px to the left
            # and ending 118px below the control origin.
            var map_scale := clampf((unit_panel.position.x - 16.0) / 280.0, 0.1, 1.0)
            minimap.scale = Vector2.ONE * map_scale
            minimap.position = Vector2(8.0 + 25.0 * map_scale,
                maxf(12.0, hud.size.y - 64.0 - lift - 118.0 * map_scale))
    order_panel.resized.connect(position_lower_hud, Object.CONNECT_DEFERRED)
    hud.resized.connect(position_lower_hud, Object.CONNECT_DEFERRED)
    hud.visible = false


func toggle_go_to() -> void:
    var map := game.get_node("Map")
    var current: Dictionary = JSON.parse_string(game.unit_interface())
    if not current.get("can_go_to", false) or map.movement_playing():
        return
    go_to_selection = Vector2i(int(current.turn), int(current.selected))
    map.set_route_mode(not map.route_active())
    unit_buttons.goto.set_pressed_no_signal(map.route_active())


func refresh_go_to(data: Dictionary, moving: bool) -> void:
    var map: Node = game.get_node("Map")
    var ready := bool(data.get("can_go_to", false))
    var selection := Vector2i(int(data.get("turn", -1)), int(data.get("selected", -1)))
    unit_buttons.goto.disabled = not ready or moving
    if not ready:
        go_to_selection = Vector2i(-1, -1)
    if unit_buttons.goto.disabled:
        if map.route_active():
            map.set_route_mode(false)
    elif selection != go_to_selection and not map.bombard_active() and not map.rebase_active() \
            and not native_interface.visible and not campaign_dialog_visible() \
            and not map_context.menu.visible and not map_context.terrain_info.visible:
        go_to_selection = selection
        map.set_route_mode(true)
    unit_buttons.goto.set_pressed_no_signal(map.route_active())


func refresh_selected_unit() -> void:
    go_to_selection = Vector2i(-1, -1)
    refresh_unit_hud()


func select_next_unit(wait: bool) -> void:
    status.text = game.wait_unit() if wait else game.next_unit()
    refresh_selected_unit()


func center_selected_unit() -> void:
    if int(unit_data.get("selected", -1)) >= 0:
        game.center_on_tile(int(unit_data.x), int(unit_data.y))


func toggle_bombard() -> void:
    var map := game.get_node("Map")
    var ready := bool(unit_data.get("active", false)) and bool(unit_data.get("can_bombard", false))
    map.set_bombard_mode(ready and not map.movement_playing() and not map.bombard_active())
    unit_buttons.bombard.set_pressed_no_signal(map.bombard_active())


func show_war_order(action: String, x: int, y: int, response: String) -> void:
    if native_interface.visible or campaign_dialog_visible() or presenting_turn:
        return
    var quote: Variant = JSON.parse_string(response)
    if quote is Dictionary and quote.has("token"):
        native_interface.show_war_order(action, quote, confirm_war_order.bind(action, x, y, str(quote.token)))
        preview_audio("UI", "popups.info")


func confirm_war_order(action: String, x: int, y: int, token: String) -> void:
    var result: String = game.confirm_war_order(action, x, y, token)
    status.text = result
    if result.begins_with("Native command error: "):
        show_file_error("Could not issue order", result.trim_prefix("Native command error: "))
    refresh_unit_hud()


func open_worker_orders() -> void:
    var data: Dictionary = JSON.parse_string(game.advisor_interface("worker-orders", ""))
    native_interface.show_worker_orders(data)


func worker_job_caption(job: Array) -> String:
    var time := int(job[2])
    var duration := "No progress possible" if time < 0 else "%d turn%s" % [time, "" if time == 1 else "s"]
    return "%s  ·  %s" % [job[1], duration]


func worker_order_texture(action: String, state: String = "normal") -> Texture2D:
    if action == "unit_build_cobblestone_road":
        if cobblestone_order_icon == null:
            var image := Image.load_from_file("res://native/merchant_art/cobblestone_order.png")
            if image != null and not image.is_empty():
                cobblestone_order_icon = ImageTexture.create_from_image(image)
        return cobblestone_order_icon
    var art: Dictionary = hud_art.get("ui", {}).get("unit_control", {}).get(action, {})
    return hud_texture(art.get(state, {}))


func refresh_worker_buttons(enabled: bool, can_work: bool) -> void:
    var revision: int = game.display_revision()
    if worker_order_revision != revision:
        worker_order_revision = revision
        var jobs: Array = []
        if can_work:
            var report: Variant = JSON.parse_string(game.advisor_interface("worker-orders", ""))
            if report is Dictionary:
                jobs = report.get("orders", [])
        if jobs != worker_jobs:
            worker_jobs = jobs
            var row: HFlowContainer = unit_buttons.work.get_parent()
            for button in worker_buttons:
                row.remove_child(button)
                button.queue_free()
            worker_buttons.clear()
            var position: int = unit_buttons.work.get_index()
            for job in jobs:
                var action := str(job[4])
                var normal := worker_order_texture(action)
                if normal == null:
                    continue
                var button := TextureButton.new()
                button.name = "WorkerShortcut_%d" % int(job[0])
                button.focus_mode = Control.FOCUS_NONE
                button.texture_normal = normal
                button.texture_hover = worker_order_texture(action, "hover")
                button.texture_pressed = worker_order_texture(action, "pressed")
                button.tooltip_text = worker_job_caption(job)
                button.pressed.connect(request_worker_shortcut.bind(int(job[0])))
                row.add_child(button)
                row.move_child(button, position)
                position += 1
                worker_buttons.append(button)
    for button in worker_buttons:
        button.disabled = not enabled


func request_worker_shortcut(job: int) -> void:
    if worker_order_revision == game.display_revision():
        native_interface.request_unit_order("work", job)


func open_special_orders() -> void:
    var data: Dictionary = JSON.parse_string(game.advisor_interface("special-orders", ""))
    native_interface.show_special_orders(data)


func special_order_shortcut(action: String) -> bool:
    var data: Dictionary = JSON.parse_string(game.advisor_interface("special-orders", ""))
    for order in data.get("orders", []):
        if order.action == action and order.enabled:
            native_interface.submit_special_order(action, order)
            return true
    return false


func request_found_city() -> void:
    native_interface.request_unit_order("found")


func request_disband() -> void:
    native_interface.request_unit_order("disband")


func worker_shortcut(key: Key) -> bool:
    if not bool(unit_data.get("can_work", false)):
        return false
    var action: String = {KEY_R: "BuildRoad", KEY_M: "BuildMine", KEY_I: "Irrigate"}.get(key, "")
    if action.is_empty():
        return false
    var data: Dictionary = JSON.parse_string(game.advisor_interface("worker-orders", ""))
    if data.get("working", false):
        native_interface.request_unit_order("stop")
        return true
    for job in data.get("orders", []):
        if job[3] == action or (key == KEY_R and job[3] == "BuildRailroad"):
            native_interface.request_unit_order("work", int(job[0]))
            return true
    return false


func submit_unit_order(action: String, job: int, quote: Dictionary, point: Vector2i, value: String) -> String:
    if game.get_node("Map").movement_playing():
        return "Wait for the current animation to finish."
    var command := "unit-order %s %d %s %s" % [action, job, quote.token, value]
    var output: String = game.apply_confirmed_unit_order(command)
    status.text = output
    if " error:" in output.get_slice("\n", 0):
        return output.get_slice("\n", 0)
    native_interface.hide()
    if action == "found":
        open_founded_city.call_deferred(point)
    elif action == "work":
        present_turn_events(output)
    return ""


func open_founded_city(point: Vector2i) -> void:
    while game.get_node("Map").movement_playing():
        await get_tree().process_frame
        if native_interface.visible:
            return
    var data: Dictionary = JSON.parse_string(game.map_context_data(point.x, point.y))
    if data.get("city") is Dictionary:
        selected_city = int(data.city.id)
        selected_resident = 0
        show_production()


func selected_worker_clicked() -> void:
    var snapshot: Dictionary = JSON.parse_string(game.unit_interface())
    if not native_interface.visible and not str(snapshot.get("worker_job", "")).is_empty():
        native_interface.request_unit_order("stop")


func toggle_rebase() -> void:
    var map := game.get_node("Map")
    if map.rebase_active():
        map.cancel_rebase()
    elif bool(unit_data.get("active", false)) and bool(unit_data.get("can_rebase", false)) and not map.movement_playing():
        status.text = game.begin_rebase()
        if not map.rebase_active():
            native_interface.show_report("Rebase", status.text)
    unit_buttons.rebase.set_pressed_no_signal(map.rebase_active())


func select_cargo_unit(turn: int, selected: int, member: int) -> void:
    status.text = game.command("transport-select %d %d %d" % [turn, selected, member])
    if not " error:" in status.text:
        refresh_selected_unit()
        center_selected_unit()


func issue_cargo_order(turn: int, selected: int, action: String, carrier: int) -> void:
    status.text = game.command("transport-order %d %d %s %d" % [turn, selected, action, carrier])
    refresh_unit_hud()


func issue_automation(action: String) -> void:
    status.text = game.command(action)
    present_turn_events(status.text)


func refresh_unit_hud(snapshot: Variant = null) -> void:
    if unit_status == null:
        return
    if presenting_turn and not is_instance_valid(autopilot):
        stop_turn_ready_reminder()
        unit_panel.set_turn_state(false, false, false)
        unit_panel.clear_unit()
        unit_panel.get_node("Status").text = ""
        hud_status.text = "Processing turn events…"
        transport_panel.update_transport({}, true)
        next_turn_button.disabled = true
        unit_status.text = ""
        unit_status.hide()
        for button in unit_buttons.values():
            button.disabled = true
        for button in worker_buttons:
            button.disabled = true
        return
    var data = JSON.parse_string(game.unit_interface()) if snapshot == null else snapshot
    if not data is Dictionary:
        return
    var observing := bool(data.get("observer", false))
    if observing != bool(unit_data.get("observer", false)):
        for button in unit_buttons.values():
            button.visible = not observing
    unit_data = data
    if is_instance_valid(exchange_button):
        exchange_button.visible = bool(data.get("harbor_trade", false))
        update_trade_alert(data)
    var selected = int(data.get("selected", -1)) >= 0
    var available = int(data.get("available", 0))
    var active := bool(data.get("active", false))
    var map := game.get_node("Map")
    var moving: bool = map.movement_playing()
    var can_step := (bool(data.get("observer_ready", false)) and observer_turns_remaining == 0
        and not is_instance_valid(autopilot))
    var can_end := (active or can_step) and not moving
    var ready_to_end := can_end and available == 0 and not selected
    unit_panel.set_turn_state(can_end, ready_to_end, selected)
    if not ready_to_end or observing:
        stop_turn_ready_reminder()
    next_turn_button.disabled = not can_end
    next_turn_button.text = "Next Turn" if selected else "Next Turn  ·  E"
    next_turn_button.tooltip_text = "Let the AI play the next turn" if observing else "Finish your turn and let the other civilizations play"
    diplomacy_button.disabled = observing
    var summary: String = game.campaign_status()
    var fields := summary.split(" | ")
    if fields.size() >= 4:
        unit_panel.get_node("Status").text = fields[0] + "  ·  " + fields[1] + "\n" + fields[2] + "\n" + fields[3]
    else:
        unit_panel.get_node("Status").text = summary
    if not selected:
        portrait_unit_id = -1
        portrait.clear()
        unit_panel.clear_unit()
        if observing:
            unit_status.text = "%d turns remaining" % observer_turns_remaining if observer_turns_remaining > 0 else ""
            if is_instance_valid(autopilot):
                unit_status.text = "Autopilot Mode"
        else:
            unit_status.text = "Select a unit" if available > 0 else "No units need orders"
            unit_status.text += "  •  " + str(available) + " awaiting orders"
    else:
        var orders: Array[String] = []
        if int(data.stack) > 1:
            orders.append("%d units here · click to cycle" % int(data.stack))
        if data.fortified:
            orders.append("Fortified")
        if data.automating:
            orders.append("Automated")
        if data.exploring:
            orders.append("Exploring")
        if not str(data.worker_job).is_empty():
            orders.append(str(data.worker_job))
        unit_status.text = "  •  ".join(orders)
        var unit_id := int(data.selected)
        var prototype := int(data.get("prototype", -1))
        if portrait_unit_id != unit_id or portrait_prototype != prototype:
            portrait_unit_id = unit_id
            portrait_prototype = prototype
            portrait = game.unit_portrait(unit_id, int(data.x), int(data.y))
        unit_panel.show_unit(str(data.status_text), portrait.get("base"), portrait.get("clothing"),
            portrait.get("tint", Color.WHITE))
    unit_buttons.found.disabled = not selected or not data.can_found
    unit_buttons.found.text = "Found Village" if bool(data.get("will_found_village", false)) else "Found City"
    unit_buttons.found.tooltip_text = unit_buttons.found.text
    unit_buttons.work.visible = bool(data.get("can_work", false)) or not str(data.get("worker_job", "")).is_empty()
    unit_buttons.work.disabled = not active or moving
    refresh_worker_buttons(active and not moving, bool(data.get("can_work", false)))
    unit_buttons.special.visible = bool(data.get("has_special_orders", false))
    unit_buttons.special.disabled = not active or moving
    unit_buttons.center.disabled = not selected
    refresh_go_to(data, moving)
    if map.route_active():
        unit_status.text = map.route_hint()
    unit_buttons.bombard.visible = selected and bool(data.get("can_bombard", false))
    unit_buttons.bombard.disabled = not active or moving
    if (not unit_buttons.bombard.visible or unit_buttons.bombard.disabled) and map.bombard_active():
        map.set_bombard_mode(false)
    unit_buttons.bombard.set_pressed_no_signal(map.bombard_active())
    if map.bombard_active():
        unit_status.text = "Click a tile to bombard. Right-click or Esc to cancel."
    unit_buttons.rebase.visible = selected and bool(data.get("can_rebase", false))
    unit_buttons.rebase.disabled = not active or moving
    if (not unit_buttons.rebase.visible or unit_buttons.rebase.disabled) and map.rebase_active():
        map.cancel_rebase()
    unit_buttons.rebase.set_pressed_no_signal(map.rebase_active())
    if map.rebase_active():
        unit_status.text = str(map.rebase_hint()).trim_suffix(". Right-click or Esc to cancel.")
    transport_panel.update_transport(data, moving)
    unit_buttons.skip.disabled = not selected
    unit_buttons.next.disabled = available == 0
    unit_buttons.wait.disabled = not selected or not data.can_wait
    unit_buttons.fortify.disabled = not selected or not data.can_fortify or data.fortified
    unit_buttons.automate.disabled = not selected or not data.can_automate
    unit_buttons.automate.text = "Stop Automation" if selected and data.automating else "Automate"
    unit_buttons.explore.disabled = not selected or not active or not data.can_explore
    unit_buttons.explore.text = "Stop Exploring" if selected and data.exploring else "Explore"
    unit_buttons.explore.tooltip_text = unit_buttons.explore.text + " (E)"
    unit_buttons.disband.disabled = not selected or not data.can_disband
    if moving:
        unit_status.text = "Unit moving…"
        for button in unit_buttons.values():
            button.disabled = true
    unit_status.visible = not unit_status.text.is_empty()


func show_native_hud() -> void:
    portrait_unit_id = -1
    portrait.clear()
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
    start_new_campaign($CanvasLayer/Civilization.text, $CanvasLayer/Difficulty.text)


func set_preference(section: String, key: String, value: Variant) -> void:
    preferences.set_value(section, key, value)
    var result := preferences.save(PREFERENCES_FILE)
    if result != OK:
        push_warning("Could not save preferences: " + error_string(result))


func set_map_grid(enabled: bool) -> void:
    show_map_grid = enabled
    game.get_node("Map").set_map_overlays(show_map_grid, show_undiscovered_resources)
    set_preference("map", "grid", enabled)


func set_map_resources(enabled: bool) -> void:
    show_undiscovered_resources = enabled
    game.get_node("Map").set_map_overlays(show_map_grid, show_undiscovered_resources)


func set_unit_animations(enabled: bool) -> void:
    animate_units = enabled
    game.get_node("Map").set_animations_enabled(enabled and not unit_data.get("observer", false))
    set_preference("map", "animate_units", enabled)


func toggle_map_zoom() -> void:
    var map: Node = game.get_node("Map")
    var zoom: float = map.map_zoom()
    var target := 0.5 if is_equal_approx(zoom, 1.0) else 1.0
    map.zoom_by(target / zoom)


func prompt_for_research() -> bool:
    return bool(preferences.get_value("game", "prompt_for_research", true))


func autosave_count() -> int:
    return clampi(int(preferences.get_value("game", "autosave_count", 5)), 0, 99)


func default_ai_aggressiveness() -> String:
    return str(preferences.get_value("game", "ai_aggressiveness", "balanced"))


func ai_aggressiveness(in_campaign: bool, selection := "") -> Dictionary:
    if in_campaign:
        var response: Variant = JSON.parse_string(game.advisor_interface("experimental-aggressiveness", selection))
        return response if response is Dictionary else {"error": "Could not read the campaign's AI settings."}
    if not selection.is_empty():
        set_preference("game", "ai_aggressiveness", selection)
        OS.set_environment("OPENCIV3_AI_AGGRESSIVENESS", selection)
    return {"level": default_ai_aggressiveness(), "editable": true}


func show_preferences(parent: Node) -> void:
    if parent.has_node("PreferencesPanel") or campaign_dialog_visible():
        return
    if parent == native_interface:
        native_interface.clear_panel()
    var panel := PREFERENCES.new()
    panel.name = "PreferencesPanel"
    panel.shell = self
    panel.in_campaign = parent == native_interface
    if parent == native_interface:
        panel.closed.connect(native_interface.hide)
    parent.add_child(panel)


func audio_volume(channel: String) -> int:
    return clampi(int(preferences.get_value("audio", channel, 100)), 0, 100)


func apply_audio_volume(channel: String, percent: int) -> void:
    var index := AudioServer.get_bus_index(channel)
    if index < 0:
        return
    AudioServer.set_bus_mute(index, percent == 0)
    if percent > 0:
        AudioServer.set_bus_volume_db(index, linear_to_db(percent / 100.0))


func play_catalog_audio(key: String, player: AudioStreamPlayer) -> void:
    var relative: String = audio_catalog.get(key, "")
    if relative.is_empty():
        return
    var path: String = game.resolve_classic_asset(relative)
    if not path.is_empty() and audio_cache.cache_stream(path):
        audio_cache.stop_stream(player)
        audio_cache.play_cached(path, player)


func play_turn_ready_reminder() -> void:
    if (presenting_turn or unit_data.get("observer", false) or not unit_panel.is_visible_in_tree()
            or native_interface.visible or campaign_dialog_visible()):
        return
    var now := Time.get_ticks_msec()
    if now >= next_turn_reminder_at:
        next_turn_reminder_at = now + TURN_REMINDER_INTERVAL_MS
        play_catalog_audio("turn.ready", turn_ready_player)


func stop_turn_ready_reminder() -> void:
    next_turn_reminder_at = 0
    if turn_ready_player.playing:
        audio_cache.stop_stream(turn_ready_player)


func preview_audio(channel: String, key: String) -> void:
    preview_player.bus = channel
    play_catalog_audio(key, preview_player)


func configure_classic_media() -> void:
    var settings := ConfigFile.new()
    settings.load(MEDIA_SETTINGS)
    var saved := str(settings.get_value("locations", "civ3InstallDir", ""))
    for candidate: String in [saved, game.detected_media_directory()]:
        if not candidate.is_empty() and game.select_media_directory(candidate).is_empty():
            classic_media_directory = candidate
            return
    game.select_media_directory("")


func remember_classic_media(directory: String) -> String:
    var error: String = game.select_media_directory(directory)
    if not error.is_empty():
        return error
    var settings := ConfigFile.new()
    settings.set_value("locations", "civ3InstallDir", directory)
    var result := settings.save(MEDIA_SETTINGS)
    if result != OK:
        game.select_media_directory(classic_media_directory)
        return "Could not save the installation location: " + error_string(result)
    return ""


func start_new_campaign(civilization: String, difficulty: String) -> String:
    var result: String = game.start_with_options(civilization, difficulty)
    if " error:" in result.get_slice("\n", 0):
        status.text = result
        return result
    enter_campaign(result)
    return ""


func campaign_save_path() -> String:
    if experimental_ai:
        return save_directory.path_join("openciv3-experimental.c7py")
    var filename := "openciv3-reference.c7py" if save_mode() == "reference" else "openciv3-native.c7native"
    return save_directory.path_join(filename)


func save_mode() -> String:
    if experimental_ai:
        return "experimental"
    return "reference" if OS.has_environment("OPENCIV3_REFERENCE_ROOT") else "native"


func campaign_file_dialog(title: String, mode: FileDialog.FileMode, filters: PackedStringArray) -> FileDialog:
    var picker := FileDialog.new()
    picker.title = title
    picker.file_mode = mode
    picker.access = FileDialog.ACCESS_FILESYSTEM
    picker.filters = filters
    picker.transient = true
    picker.exclusive = true
    picker.min_size = Vector2i(320, 260)
    add_child(picker)
    return picker


func build_campaign_dialogs() -> void:
    var python_save := "*.c7py ; OpenCiv3 saves"
    var checkpoint := "*.c7native ; OpenCiv3 native checkpoints"
    var save_filter := python_save if save_mode() != "native" else checkpoint
    save_dialog = campaign_file_dialog("Save Game", FileDialog.FILE_MODE_SAVE_FILE, [save_filter])
    save_dialog.file_selected.connect(save_campaign_file)
    var load_filters := PackedStringArray([python_save])
    if save_mode() == "native":
        load_filters.append(checkpoint)
    load_dialog = campaign_file_dialog("Load Game", FileDialog.FILE_MODE_OPEN_FILE, load_filters)
    load_dialog.file_selected.connect(load_campaign_file)
    file_error = AcceptDialog.new()
    file_error.transient = true
    file_error.exclusive = true
    file_error.dialog_autowrap = true
    file_error.min_size = Vector2i(320, 120)
    add_child(file_error)
    leave_dialog = ConfirmationDialog.new()
    leave_dialog.transient = true
    leave_dialog.exclusive = true
    leave_dialog.dialog_autowrap = true
    leave_dialog.min_size = Vector2i(320, 120)
    leave_dialog.confirmed.connect(leave_campaign)
    add_child(leave_dialog)
    var settings := ConfigFile.new()
    if settings.load(SAVE_PICKER_SETTINGS) == OK:
        latest_save = str(settings.get_value(save_mode(), "latest", ""))


func campaign_dialog_visible() -> bool:
    return (save_dialog.visible or load_dialog.visible or file_error.visible or leave_dialog.visible
        or (is_instance_valid(native_menu) and (is_instance_valid(native_menu.scenario_setup)
            or native_menu.has_node("CreditsScreen"))))


func show_file_error(title: String, message: String) -> void:
    file_error.title = title
    file_error.dialog_text = message
    file_error.popup_centered()


func remember_save(path: String) -> void:
    latest_save = path
    var settings := ConfigFile.new()
    settings.load(SAVE_PICKER_SETTINGS)
    settings.set_value(save_mode(), "latest", path)
    if settings.save(SAVE_PICKER_SETTINGS) != OK:
        push_warning("Could not remember the last OpenCiv3 save path")


func open_save_dialog() -> void:
    if campaign_dialog_visible() or game.get_node("Map").movement_playing() or turns_remaining > 0:
        return
    var default_path := ProjectSettings.globalize_path(campaign_save_path())
    var folder := latest_save.get_base_dir()
    if folder.is_empty() or not DirAccess.dir_exists_absolute(folder):
        folder = default_path.get_base_dir()
        var result := DirAccess.make_dir_recursive_absolute(folder)
        if result != OK:
            show_hud_notice("Could not open the configured save folder: " + error_string(result))
            folder = ProjectSettings.globalize_path("user://")
    save_dialog.current_dir = folder
    save_dialog.current_file = default_path.get_file()
    native_interface.hide()
    save_dialog.popup_centered_clamped(Vector2i(700, 500))


func open_load_dialog() -> void:
    if classic_media_directory.is_empty() or campaign_dialog_visible() \
            or game.get_node("Map").movement_playing() or turns_remaining > 0:
        return
    if is_instance_valid(native_menu) and (native_menu.has_node("WorldSetup") or native_menu.has_node("PreferencesPanel")):
        return
    var default_path := ProjectSettings.globalize_path(campaign_save_path())
    var path := latest_save if FileAccess.file_exists(latest_save) else default_path
    if not FileAccess.file_exists(path) and autosaves != null and FileAccess.file_exists(autosaves.latest):
        path = autosaves.latest
    var folder := path.get_base_dir()
    load_dialog.current_dir = folder if DirAccess.dir_exists_absolute(folder) else ProjectSettings.globalize_path("user://")
    load_dialog.current_file = path.get_file() if FileAccess.file_exists(path) else ""
    native_interface.hide()
    load_dialog.popup_centered_clamped(Vector2i(700, 500))


func save_campaign_file(path: String) -> void:
    save_dialog.hide()
    var extension := campaign_save_path().get_extension()
    if path.get_extension().to_lower() != extension:
        show_file_error("Could not save game", "Use the .%s extension for this game." % extension)
        return
    var result: String = game.save_game(path)
    if result.begins_with("Saved "):
        remember_save(path)
        show_hud_notice("Saved " + path.get_file())
    else:
        show_file_error("Could not save game", result)


func load_campaign_file(path: String) -> void:
    load_dialog.hide()
    var error := open_campaign(path)
    if not error.is_empty():
        show_file_error("Could not load game", error)
    else:
        remember_save(path)
        show_hud_notice("Loaded " + path.get_file())


func confirm_leave_campaign(quit_game: bool) -> void:
    if campaign_dialog_visible():
        return
    quit_after_confirmation = quit_game
    leave_dialog.title = "Quit Game" if quit_game else "Return to Main Menu"
    leave_dialog.ok_button_text = "Quit Game" if quit_game else "Return to Menu"
    leave_dialog.dialog_text = "Progress since your last save will be lost."
    native_interface.hide()
    leave_dialog.popup_centered()


func leave_campaign() -> void:
    if quit_after_confirmation:
        quit_game()
    else:
        get_tree().reload_current_scene.call_deferred()


func quit_game() -> void:
    audio_cache.request_quit()


func load_menu_game() -> void:
    open_campaign(campaign_save_path())


func open_campaign(path: String) -> String:
    var result: String = game.load_game(path)
    if " load error:" in result.get_slice("\n", 0):
        status.text = result
        return result
    enter_campaign(result)
    return ""


func start_scenario(path: String) -> String:
    if is_instance_valid(native_menu) and (game.has_method("prepare_scenario") or OS.has_environment("OPENCIV3_REFERENCE_ROOT")):
        native_menu.show_scenario_options(path)
        return ""
    return finish_scenario_start(game.load_biq(path))


func finish_scenario_start(result: String) -> String:
    status.text = result
    if result.begins_with("BIQ load error:"):
        return result
    enter_campaign(result)
    return ""


func show_dawn_of_civilization() -> void:
    var data: Variant = JSON.parse_string(game.advisor_interface("dawn", ""))
    if data is Dictionary and data.has("leader"):
        native_interface.show_dawn(data)
        preview_audio("UI", "popups.info")


func enter_campaign(result: String) -> void:
    map_click_revision += 1
    if is_instance_valid(map_context):
        map_context.terrain_info.hide()
    close_native_menu()
    audio_cache.stop_stream(title_music)
    stop_turn_ready_reminder()
    show_native_hud()
    selected_city = 0
    selected_resident = 0
    prepared_turn = -1
    native_interface.reset_palace()
    foreign_advisor_tab = "treaties"
    research_picture.clear()
    hud_notice = ""
    hud_notice_until = 0
    map_order_notice = ""
    active_map_order_notice = null
    latest_trade_alert = -1
    acknowledged_trade_alert = -1
    for notice in get_tree().get_nodes_in_group("campaign_map_notices"):
        notice.hide()
        notice.queue_free()
    turn_report = ""
    turn_report_unread = false
    turn_report_lines.clear()
    turn_dialogs.clear()
    pending_trade_message = ""
    presenting_turn = false
    observer_turns_remaining = 0
    stop_autopilot()
    var map: Node = game.get_node("Map")
    map.finish_movement()
    map.set_animations_enabled(animate_units)
    game.take_turn_notices()
    var current: Dictionary = JSON.parse_string(game.unit_interface())
    presented_victory = current.get("victory", {})
    autosaves = CAMPAIGN_AUTOSAVES.new(save_directory, save_mode(), campaign_save_path().get_extension())
    status.text = result
    go_to_selection = Vector2i(-1, -1)
    refresh_unit_hud(current)
    refresh_hud_notice()


func prepare_human_turn() -> void:
    if (not $CanvasLayer/GameHUD.is_visible_in_tree() or not unit_data.get("active", false)
            or native_interface.visible or campaign_dialog_visible() or presenting_turn
            or game.get_node("Map").movement_playing()):
        return
    var turn := int(unit_data.get("turn", -1))
    if turn < 0 or turn == prepared_turn:
        return
    prepared_turn = turn
    var report := ""
    var government_needed := bool(unit_data.get("government_needed", false))
    if not government_needed and unit_data.get("research_needed", false):
        report = game.command("research prompt" if prompt_for_research() else "research automatic")
    if autosaves != null:
        var error: String = autosaves.write(game, turn, autosave_count())
        if not error.is_empty():
            show_hud_notice("Autosave failed: " + error)
    if government_needed:
        show_economy()
    elif report.begins_with("Choose research"):
        show_research_prompt()


func set_observer_mode(enabled: bool, turns := 0) -> void:
    var result: String = game.command("observer on" if enabled else "observer off")
    if result.begins_with("Native command error") or not (result.begins_with("Observer Mode") or result.begins_with("Resumed playing")):
        show_file_error("Could not change Observer Mode", result)
        return
    observer_turns_remaining = turns if enabled else 0
    if not enabled:
        stop_autopilot()
    native_interface.hide()
    var map: Node = game.get_node("Map")
    map.set_animations_enabled(animate_units and not enabled)
    if not enabled:
        map.set_tile_coordinates(false)
    status.text = result
    refresh_unit_hud()


func start_autopilot(result: String, plan: Dictionary) -> void:
    var activation: String = game.command("autopilot on")
    enter_campaign(result)
    if not activation.begins_with("Autopilot Mode"):
        show_file_error("Could not start Autopilot Mode", activation)
        return
    autopilot = preload("res://native/autopilot.gd").new()
    autopilot.shell = self
    autopilot.civilization = str(plan.civilization)
    $CanvasLayer.add_child(autopilot)
    refresh_unit_hud()
    print("Autopilot Mode follows %s on seed %d with %d civilizations" % [plan.civilization, plan.seed, plan.opponents.size() + 1])
    print(game.map_options_report().get_slice("\n", 0))
    print(activation.get_slice("\n", 0))


func stop_autopilot() -> void:
    if is_instance_valid(autopilot):
        autopilot.queue_free()
        autopilot = null
        presenting_turn = false


func step_observer() -> void:
    status.text = game.command("observer-step")
    refresh_unit_hud()
    if not unit_data.get("observer_ready", false) or " error:" in status.text:
        observer_turns_remaining = 0


func end_turn() -> void:
    var map := game.get_node("Map")
    if map.movement_playing() or native_interface.visible or campaign_dialog_visible() or presenting_turn:
        return
    map.set_route_mode(false)
    map.set_bombard_mode(false)
    map.cancel_rebase()
    if unit_data.get("observer", false):
        if not is_instance_valid(autopilot) and observer_turns_remaining == 0 and unit_data.get("observer_ready", false):
            step_observer()
        return
    var warning: Dictionary = JSON.parse_string(game.riot_warning())
    if warning.has("error"):
        show_file_error("Could not check city happiness", str(warning.error))
        return
    if not warning.is_empty():
        map.center_tile(int(warning.x), int(warning.y))
        native_interface.show_riot_warning(warning)
        preview_audio("UI", "popups.info")
        return
    commit_end_turn()


func confirm_riot_warning(turn: int) -> void:
    var current: Dictionary = JSON.parse_string(game.unit_interface())
    if current.get("active", false) and int(current.get("turn", -1)) == turn:
        commit_end_turn()


func commit_end_turn() -> void:
    stop_turn_ready_reminder()
    unit_panel.set_turn_state(false, false, false)
    status.text = game.command("end interactive")
    present_turn_events(status.text)


func _input(event: InputEvent) -> void:
    if game == null or native_interface == null or native_interface.visible or campaign_dialog_visible() or presenting_turn:
        return
    if not event is InputEventKey or not event.pressed or event.echo:
        return
    if event.ctrl_pressed or event.shift_pressed or event.alt_pressed or event.meta_pressed:
        return
    var key: Key = event.physical_keycode if event.physical_keycode != 0 else event.keycode
    if not $CanvasLayer/GameHUD.is_visible_in_tree():
        return
    var focus := get_viewport().gui_get_focus_owner()
    if focus is LineEdit or focus is TextEdit:
        return
    if is_instance_valid(map_context) and (map_context.menu.visible or map_context.terrain_info.visible):
        return
    if key == KEY_CAPSLOCK:
        set_unit_animations(not animate_units)
        get_viewport().set_input_as_handled()
        return
    if game.get_node("Map").movement_playing():
        return
    if key == KEY_H:
        game.center_on_capital()
        get_viewport().set_input_as_handled()
    elif key == KEY_E:
        get_viewport().set_input_as_handled()
        if int(unit_data.get("selected", -1)) >= 0:
            var explore: Button = unit_buttons.explore
            if explore.visible and not explore.disabled:
                explore.pressed.emit()
        elif not next_turn_button.disabled:
            end_turn()
    elif key in [KEY_SPACE, KEY_ENTER, KEY_KP_ENTER]:
        get_viewport().set_input_as_handled()
        if key == KEY_SPACE and unit_data.get("can_wait", false):
            unit_buttons.skip.pressed.emit()
            refresh_unit_hud()
        elif not next_turn_button.disabled and int(unit_data.get("available", 0)) == 0:
            end_turn()
    elif UNIT_STEP_KEYS.has(key) and move_with_keyboard(key):
        get_viewport().set_input_as_handled()


func move_with_keyboard(key: Key) -> bool:
    var offset: Vector2i = UNIT_STEP_KEYS[key]
    var map: Node = game.get_node("Map")
    var current: Variant = JSON.parse_string(game.unit_interface())
    if current is Dictionary and current.get("active", false) and int(current.get("selected", -1)) >= 0:
        map_click_revision += 1
        map.set_route_mode(false)
        map.set_bombard_mode(false)
        map.cancel_rebase()
        game.request_step(int(current.x) + offset.x, int(current.y) + offset.y)
        refresh_unit_hud()
        return true
    if key in [KEY_LEFT, KEY_RIGHT, KEY_UP, KEY_DOWN]:
        map.pan_by(Vector2(offset) * -32.0)
        return true
    return false


func _unhandled_input(event: InputEvent) -> void:
    if game == null or native_interface.visible or campaign_dialog_visible() or presenting_turn:
        return
    if event is InputEventKey:
        if not event.pressed or event.echo or game.get_node("Map").movement_playing():
            return
        var shortcut: Key = event.physical_keycode if event.physical_keycode != 0 else event.keycode
        if (event.ctrl_pressed and event.alt_pressed and event.shift_pressed and not event.meta_pressed
                and $CanvasLayer/GameHUD.is_visible_in_tree()):
            if shortcut == KEY_O:
                if unit_data.get("observer", false):
                    set_observer_mode(false)
                elif unit_data.get("active", false) and unit_data.get("victory", {}).is_empty():
                    native_interface.show_observer_setup(true)
                get_viewport().set_input_as_handled()
                return
            if shortcut == KEY_G and unit_data.get("observer", false):
                var map: Node = game.get_node("Map")
                map.set_tile_coordinates(not map.shows_tile_coordinates())
                get_viewport().set_input_as_handled()
                return
        if event.ctrl_pressed:
            if not event.shift_pressed and not event.alt_pressed and not event.meta_pressed \
                    and $CanvasLayer/GameHUD.is_visible_in_tree():
                if shortcut == KEY_T and unit_data.get("harbor_trade", false):
                    native_interface.show_harbor_exchange(-1, "shop", "map")
                    get_viewport().set_input_as_handled()
                    return
                if shortcut == KEY_M:
                    native_interface.show_game_menu()
                    get_viewport().set_input_as_handled()
                    return
                if shortcut == KEY_Q:
                    confirm_leave_campaign(false)
                    get_viewport().set_input_as_handled()
                    return
            if event.keycode == KEY_S and $CanvasLayer/GameHUD.is_visible_in_tree():
                open_save_dialog()
                get_viewport().set_input_as_handled()
            elif event.keycode == KEY_L:
                open_load_dialog()
                get_viewport().set_input_as_handled()
            elif event.keycode == KEY_P:
                if is_instance_valid(native_menu) and not native_menu.has_node("WorldSetup"):
                    show_preferences(native_menu)
                elif $CanvasLayer/GameHUD.is_visible_in_tree():
                    show_preferences(native_interface)
                get_viewport().set_input_as_handled()
            elif event.keycode == KEY_G and $CanvasLayer/GameHUD.is_visible_in_tree():
                set_map_grid(not show_map_grid)
                get_viewport().set_input_as_handled()
            return
        if event.shift_pressed and not event.alt_pressed and not event.meta_pressed and $CanvasLayer/GameHUD.is_visible_in_tree():
            if (shortcut == KEY_P and special_order_shortcut("pillage")) or (shortcut == KEY_S and special_order_shortcut("seize")):
                get_viewport().set_input_as_handled()
                return
        if not event.shift_pressed and not event.alt_pressed and not event.meta_pressed and transport_panel.handle_key(shortcut):
            get_viewport().set_input_as_handled()
            return
        if not event.shift_pressed and not event.alt_pressed and not event.meta_pressed \
                and $CanvasLayer/GameHUD.is_visible_in_tree() and worker_shortcut(shortcut):
            get_viewport().set_input_as_handled()
            return
        if event.keycode == KEY_G and $CanvasLayer/GameHUD.is_visible_in_tree():
            toggle_go_to()
            get_viewport().set_input_as_handled()
        elif event.keycode == KEY_B and $CanvasLayer/GameHUD.is_visible_in_tree():
            if not unit_buttons.found.disabled:
                request_found_city()
            else:
                toggle_bombard()
            get_viewport().set_input_as_handled()
        elif event.keycode == KEY_R and $CanvasLayer/GameHUD.is_visible_in_tree() and unit_buttons.rebase.visible:
            toggle_rebase()
            get_viewport().set_input_as_handled()
        elif event.keycode == KEY_ESCAPE and game.get_node("Map").rebase_active():
            game.get_node("Map").cancel_rebase()
            get_viewport().set_input_as_handled()
        elif event.keycode == KEY_ESCAPE and game.get_node("Map").bombard_active():
            game.get_node("Map").set_bombard_mode(false)
            get_viewport().set_input_as_handled()
        elif event.keycode == KEY_ESCAPE and game.get_node("Map").route_active():
            game.get_node("Map").set_route_mode(false)
            get_viewport().set_input_as_handled()
        elif event.keycode == KEY_ESCAPE and $CanvasLayer/GameHUD.is_visible_in_tree():
            confirm_leave_campaign(true)
            get_viewport().set_input_as_handled()
        elif event.keycode in REPORT_KEYS and $CanvasLayer/GameHUD.is_visible_in_tree():
            show_civilization_report(REPORT_KEYS[event.keycode])
            get_viewport().set_input_as_handled()
        elif event.keycode in [KEY_F1, KEY_F6] and $CanvasLayer/GameHUD.is_visible_in_tree():
            if event.keycode == KEY_F1:
                show_economy()
            else:
                show_research()
            get_viewport().set_input_as_handled()
        elif event.keycode in [KEY_F8, KEY_F10] and $CanvasLayer/GameHUD.is_visible_in_tree():
            show_victory(event.keycode == KEY_F10)
            get_viewport().set_input_as_handled()
        elif event.keycode == KEY_F9 and $CanvasLayer/GameHUD.is_visible_in_tree():
            native_interface.show_palace()
            get_viewport().set_input_as_handled()
        elif event.keycode == KEY_F:
            status.text = game.command("fortify")
        elif event.keycode == KEY_S:
            status.text = game.command("skip")
        elif shortcut in [KEY_A, KEY_D] and not event.shift_pressed and not event.alt_pressed \
                and not event.meta_pressed and $CanvasLayer/GameHUD.is_visible_in_tree():
            var button: Button = unit_buttons.automate if shortcut == KEY_A else unit_buttons.disband
            if button.visible and not button.disabled:
                button.pressed.emit()
                get_viewport().set_input_as_handled()
        elif event.keycode == KEY_N:
            select_next_unit(false)
        elif event.keycode == KEY_W:
            select_next_unit(true)
        elif event.keycode == KEY_C:
            center_selected_unit()
        elif event.keycode == KEY_Z and $CanvasLayer/GameHUD.is_visible_in_tree():
            toggle_map_zoom()
            get_viewport().set_input_as_handled()
    elif $CanvasLayer/GameHUD.is_visible_in_tree() and is_instance_valid(map_context):
        var map: Node = game.get_node("Map")
        if map.movement_playing() or map_context.menu.visible or map_context.terrain_info.visible:
            return
        if event is InputEventMouseButton and event.pressed:
            if event.button_index == MOUSE_BUTTON_WHEEL_UP:
                map.zoom_at(map.map_zoom() + 0.1, event.position)
            elif event.button_index == MOUSE_BUTTON_WHEEL_DOWN:
                map.zoom_at(map.map_zoom() - 0.1, event.position)
            else:
                return
            get_viewport().set_input_as_handled()
        elif event is InputEventMagnifyGesture and event.factor > 0.0:
            map.zoom_at(map.map_zoom() * event.factor, event.position)
            get_viewport().set_input_as_handled()


func update_trade_alert(data: Dictionary) -> void:
    if not is_instance_valid(trade_advice_button): return
    var advice: Dictionary = data.get("harbor_advice", {})
    var count := int(advice.get("unread", 0))
    var alert_id := int(advice.get("latest_id", -1))
    trade_advice_button.visible = (count > 0 and alert_id > acknowledged_trade_alert
        and bool(data.get("harbor_trade", false)) and not bool(data.get("observer", false)))
    if not trade_advice_button.visible:
        trade_dispatch.hide()
        return
    var deferred_dispatch := (is_instance_valid(native_interface) and native_interface.visible) or presenting_turn or campaign_dialog_visible()
    if deferred_dispatch or Time.get_ticks_msec() >= trade_dispatch_until: trade_dispatch.hide()
    if alert_id == latest_trade_alert: return
    trade_advice_button.text = "Trade advice (%d)" % count
    var summary := str(advice.get("summary", "Open the trade advisor to read the latest dispatch."))
    var bulletin := summary if count == 1 else "%s  (+%d more)" % [summary, count - 1]
    var messages: Array[String] = []
    for item: Dictionary in advice.get("recent", []):
        messages.append(str(item.get("summary", "")))
    trade_advice_button.tooltip_text = "\n".join(messages) if not messages.is_empty() else bulletin
    trade_advice_button.tooltip_text += "\nOpen trade advisor · %d unread" % count
    if alert_id > latest_trade_alert and not deferred_dispatch:
        # Keep the latest arrival and outcome visible together when turns bring multiple dispatches.
        var excerpts: Array[String] = []
        var recent: Array = advice.get("recent", []).duplicate()
        recent.reverse()
        if not recent.is_empty():
            excerpts.append(str(recent[0].get("summary", summary)))
            for row: Dictionary in recent.slice(1):
                if str(row.get("kind", "")) != str(recent[0].get("kind", "")):
                    excerpts.append(str(row.get("summary", "")))
                    break
        if excerpts.is_empty(): excerpts.append(summary)
        var extra := maxi(0, count - excerpts.size())
        trade_dispatch.text = "TRADE ADVISOR    ·    Open dispatches\n" + "\n".join(excerpts)
        if extra: trade_dispatch.text += "\n+%d more in the advisor" % extra
        trade_dispatch.tooltip_text = trade_advice_button.tooltip_text
        trade_dispatch.show()
        trade_dispatch.size.y = 0
        trade_dispatch_until = Time.get_ticks_msec() + 12000
        latest_trade_alert = alert_id
        show_hud_notice(bulletin)


func acknowledge_trade_alert(latest: int) -> void:
    # The reference renderer keeps its last unit snapshot until the next map command.
    # An acknowledged badge must stay closed while that snapshot is on screen.
    acknowledged_trade_alert = maxi(acknowledged_trade_alert, latest)
    if is_instance_valid(trade_advice_button):
        var summary := str(unit_data.get("harbor_advice", {}).get("summary", ""))
        if not summary.is_empty() and hud_notice.begins_with(summary):
            hud_notice_until = 0
            refresh_hud_notice()
        update_trade_alert(unit_data)


func show_hud_notice(message: String) -> void:
    hud_notice = message
    hud_notice_until = Time.get_ticks_msec() + 4000
    refresh_hud_notice()


func refresh_hud_notice() -> void:
    if hud_status == null:
        return
    if presenting_turn:
        hud_status.text = "Processing turn events…"
    elif Time.get_ticks_msec() < hud_notice_until:
        hud_status.text = hud_notice
    elif is_instance_valid(autopilot):
        hud_status.text = "Following %s" % autopilot.civilization
    elif unit_data.get("observer", false):
        hud_status.text = "Observer Mode"
    elif turn_report_unread:
        hud_status.text = "New Turn Report"
    else:
        hud_status.text = ""
    hud_status.tooltip_text = hud_status.text


func queue_map_order_notice(message: String, x: int, y: int) -> void:
    map_order_notice = message
    map_order_target = Vector2i(x, y)


func display_pending_map_order_notice() -> void:
    if map_order_notice.is_empty() or presenting_turn or native_interface.visible or campaign_dialog_visible():
        return
    var map: Node = game.get_node("Map")
    if map.movement_playing():
        return
    var message := map_order_notice
    map_order_notice = ""
    show_hud_notice(message)
    if is_instance_valid(active_map_order_notice):
        active_map_order_notice.hide()
        active_map_order_notice.queue_free()
        active_map_order_notice = null
    var center: Vector2 = map.tile_screen_position(map_order_target.x, map_order_target.y)
    if get_viewport().get_visible_rect().has_point(center):
        active_map_order_notice = show_map_notice(message, center)


func _process(delta: float) -> void:
    status_poll += delta
    if game == null or status_poll < 0.05:
        return
    status_poll = 0.0
    if (observer_turns_remaining > 0 and unit_data.get("observer_ready", false)
            and not native_interface.visible and not campaign_dialog_visible() and not presenting_turn):
        observer_turns_remaining -= 1
        step_observer()
    if turns_remaining > 0:
        status.text = game.auto_play(1)
        turns_remaining -= 1
        if status.text.contains(" proposed a trade; respond"):
            turns_remaining = 0
            show_trade_offer()
    status.text = "\n".join(game.native_status().split("\n").slice(0, 3))
    display_pending_map_order_notice()
    refresh_hud_notice()
    refresh_unit_hud()
    present_victory()
    prepare_human_turn()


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


func show_advisor(command: String, show_report := true) -> void:
    advisor_report.text = game.command(command)
    if show_report:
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


func show_civilization_report(page: String, tab := "") -> void:
    if page == "foreign":
        if not tab.is_empty():
            foreign_advisor_tab = tab
        tab = foreign_advisor_tab
    var data: Dictionary = JSON.parse_string(game.advisor_interface(page, tab))
    if data.has("error"):
        native_interface.show_report(page.capitalize(), str(data.error))
    else:
        native_interface.show_civilization_report(page, tab, data)


func show_victory(space_race := false) -> void:
    var data: Dictionary = JSON.parse_string(game.victory_interface())
    if data.has("error"):
        native_interface.show_report("Victory Status", str(data.error))
    elif space_race:
        native_interface.show_space_race(data)
    else:
        native_interface.show_victory_status(data)


func launch_spaceship() -> void:
    status.text = game.command("launch")
    if not status.text.begins_with("Spaceship launched by"):
        show_file_error("Could not launch spaceship", status.text)
        return
    native_interface.hide()
    refresh_unit_hud()
    present_victory()


func present_victory() -> void:
    var result: Dictionary = unit_data.get("victory", {})
    if result.is_empty() or result == presented_victory or native_interface.visible or presenting_turn \
            or campaign_dialog_visible() or game.get_node("Map").movement_playing():
        return
    presented_victory = result
    turns_remaining = 0
    native_interface.show_victory_result(result)


func show_production() -> void:
    map_click_revision += 1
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
    var city = JSON.parse_string(game.city_interface(selected_city))
    if city is Dictionary:
        for choice in city.production_choices:
            options.add_item(str(choice.name))
            options.set_item_metadata(options.item_count - 1, {"city": city.id, "turn": city.turn, "choice": choice})
    show_advisor("produce " + str(selected_city), false)
    var hurry_cost = game.command("hurrycost " + str(selected_city))
    if not hurry_cost.begins_with("Native command error"):
        advisor_report.text += "\n" + hurry_cost
    cities.visible = true
    options.visible = true
    $CanvasLayer/AdvisorPanel/ApplyProduction.visible = true
    $CanvasLayer/AdvisorPanel/HurryProduction.visible = true
    var resident_options = $CanvasLayer/AdvisorPanel/ResidentOptions
    resident_options.clear()
    var population: int = city.residents.size() if city is Dictionary else 0
    if selected_resident >= population:
        selected_resident = max(0, population - 1)
    for resident in range(population):
        resident_options.add_item("%d. %s" % [resident + 1, city.residents[resident].name], resident)
        if resident == selected_resident:
            resident_options.select(resident)
    resident_options.visible = true
    var citizen_options = $CanvasLayer/AdvisorPanel/CitizenOptions
    citizen_options.clear()
    if population > 0:
        var resident: Dictionary = city.residents[selected_resident]
        var current_assignment := str(resident.name)
        if resident.tile is Array:
            current_assignment = "tile %d,%d" % [int(resident.tile[0]), int(resident.tile[1])]
        var current_option := -1
        for line in game.command("citizens %d %d" % [selected_city, selected_resident]).split("\n", false):
            var identifier: String = line.get_slice(": ", 0)
            if identifier.is_valid_int():
                var label: String = line.get_slice(": ", 1)
                citizen_options.add_item(label, int(identifier))
                if label == current_assignment:
                    current_option = citizen_options.item_count - 1
        citizen_options.select(current_option)
    citizen_options.visible = true
    $CanvasLayer/AdvisorPanel/ApplyCitizen.visible = true
    refreshing_production = false
    native_interface.show_city(city)


func apply_production() -> void:
    var options = $CanvasLayer/AdvisorPanel/ProductionOptions
    if options.selected < 0:
        return
    var selection: Dictionary = options.get_item_metadata(options.selected)
    choose_city_production(int(selection.city), int(selection.turn), selection.choice)


func choose_city_production(city_id: int, turn: int, option: Dictionary, from_map := false) -> void:
    status.text = game.command("produce-choice %d %d %s %d" % [city_id, turn, str(option.kind), int(option.index)])
    if status.text.begins_with("Native command error: "):
        report_city_action(status.text.trim_prefix("Native command error: "), from_map)
    elif not from_map:
        city_feedback = ""
        show_production()


func select_production_menu_row(index: int) -> void:
    var tree := native_interface.get_node("CityProductionPopup/ProductionMenu/Choices") as Tree
    var row := tree.get_root().get_child(index)
    row.select(0)
    tree.item_selected.emit()


func apply_citizen() -> void:
    var options = $CanvasLayer/AdvisorPanel/CitizenOptions
    if options.selected < 0:
        return
    apply_resident_order("citizen %d %d %d" % [selected_city, selected_resident, options.get_selected_id()])


func click_city_portrait(index: int, specialist: bool) -> void:
    if not specialist:
        select_resident(index)
        return
    selected_resident = index
    apply_resident_order("cycle-specialist %d %d" % [selected_city, index])


func apply_resident_order(command: String) -> void:
    status.text = game.command(command)
    city_feedback = status.text.get_slice("\n", 0).trim_prefix("Native command error: ")
    show_production()


func click_map_tile(x: int, y: int, force_destination: bool) -> void:
    map_click_revision += 1
    if native_interface.visible or not $CanvasLayer/GameHUD.visible or presenting_turn or campaign_dialog_visible() \
            or map_context.menu.visible or map_context.terrain_info.visible:
        return
    var map: Node = game.get_node("Map")
    if map.movement_playing():
        return
    var selected: Dictionary = JSON.parse_string(game.unit_interface())
    refresh_go_to(selected, false)
    if map.route_active() and Vector2i(x, y) != Vector2i(int(selected.x), int(selected.y)):
        var tile: Dictionary = JSON.parse_string(game.map_context_data(x, y))
        if not force_destination and tile.get("city") != null:
            # Give a double-click on our city time to open its screen instead.
            var revision := map_click_revision
            await get_tree().create_timer(CITY_DOUBLE_CLICK_GRACE).timeout
            if revision != map_click_revision or native_interface.visible or presenting_turn \
                    or campaign_dialog_visible() or map.movement_playing() or not map.route_active():
                return
            var current: Dictionary = JSON.parse_string(game.unit_interface())
            if current.get("selected") != selected.selected or current.get("turn") != selected.turn \
                    or not current.get("can_go_to", false):
                return
        game.commit_route(x, y)
        if not map.route_active():
            go_to_selection = Vector2i(-1, -1)
        return
    game.map_clicked(x, y, 1)
    refresh_selected_unit()


func open_map_context(x: int, y: int, position: Vector2, shift: bool, alt: bool) -> void:
    map_click_revision += 1
    if native_interface.visible or not $CanvasLayer/GameHUD.visible or presenting_turn or campaign_dialog_visible():
        return
    map_context.open(x, y, position, shift, alt)


func apply_map_hurry(city_id: int) -> void:
    status.text = game.command("hurry %d" % city_id)
    var result := status.text.get_slice("\n", 0)
    if result.begins_with("Native command error: "):
        report_city_action(result.trim_prefix("Native command error: "), true)


func report_city_action(message: String, from_map: bool) -> void:
    if from_map:
        map_context.show_notice(message)
    else:
        city_feedback = message
        show_production()


func work_city_plot(city_id: int, tile: Vector2i) -> void:
    if city_id != selected_city:
        return
    status.text = game.command("workplot %d %d %d" % [city_id, tile.x, tile.y])
    city_feedback = status.text.get_slice("\n", 0).trim_prefix("Native command error: ")
    show_production()


func hurry_production() -> void:
    status.text = game.command("hurry " + str(selected_city))
    city_feedback = status.text.get_slice("\n", 0).trim_prefix("Native command error: ")
    show_production()


func select_production_city(index: int) -> void:
    if refreshing_production:
        return
    var city = $CanvasLayer/AdvisorPanel/CitySelector.get_item_id(index)
    if city != selected_city:
        city_feedback = ""
        selected_resident = 0
    selected_city = city
    show_production()


func select_resident(index: int) -> void:
    if refreshing_production:
        return
    city_feedback = ""
    selected_resident = $CanvasLayer/AdvisorPanel/ResidentOptions.get_item_id(index)
    show_production()


func show_research(era := -1, layout := -1, feedback := "", offset := Vector2i.ZERO) -> void:
    var data: Dictionary = JSON.parse_string(game.advisor_interface("science", str(era)))
    if data.has("error"):
        native_interface.show_report("Science Advisor", str(data.error))
        return
    var options: OptionButton = $CanvasLayer/AdvisorPanel/ResearchOptions
    options.clear()
    for choice in data.choices:
        options.add_item(choice[1], int(choice[0]))
    var current_index := options.get_item_index(int(data.current_id)) if data.current_id != null else -1
    if current_index >= 0:
        options.select(current_index)
    native_interface.show_science(data, layout, feedback, offset)


func show_research_prompt(feedback := "") -> void:
    var data: Dictionary = JSON.parse_string(game.advisor_interface("research-prompt", ""))
    if data.has("error"):
        native_interface.show_report("Science Advisor", str(data.error))
    elif not data.choices.is_empty():
        native_interface.show_research_prompt(data, feedback)
        preview_audio("UI", "popups.info")


func confirm_research_prompt(data: Dictionary, id: int) -> void:
    var result := choose_science(data, id, false)
    if " error:" in result:
        show_research_prompt(result)
        return
    native_interface.hide()
    prompt_pending_research()


func open_research_picture(data: Dictionary, id: int) -> void:
    research_picture = {"turn": data.turn, "free": data.free, "target": id}
    show_research()


func close_research_picture(data: Dictionary) -> void:
    native_interface.hide()
    var request := research_picture
    research_picture = {}
    if request.is_empty():
        return
    if int(request.free) > 0:
        var target := int(request.target)
        if data.turn == request.turn and not data.queue.is_empty():
            target = int(data.queue[0])
        var result := choose_science(request, target, false)
        if " error:" in result:
            show_research_prompt(result)
            return
    prompt_pending_research()


func choose_science(data: Dictionary, id: int, append: bool) -> String:
    var mode := "free" if int(data.free) > 0 else "normal"
    var planning := mode == "free" and not research_picture.is_empty()
    var action := "append" if append else "plan" if planning else "select"
    status.text = game.command("research-choice %d %s %d %s" % [int(data.turn), mode, id, action])
    return status.text.get_slice("\n", 0)


func apply_research() -> String:
    var options: OptionButton = $CanvasLayer/AdvisorPanel/ResearchOptions
    if options.selected < 0:
        return "Choose an available technology."
    var data: Dictionary = JSON.parse_string(game.advisor_interface("science", "-1"))
    return choose_science(data, options.get_selected_id(), false)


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


func domestic_data() -> Dictionary:
    var value: Variant = JSON.parse_string(game.advisor_interface("domestic", ""))
    return value if value is Dictionary else {"error": "Could not read the domestic report"}


func show_economy() -> void:
    var data := domestic_data()
    if data.has("error"):
        native_interface.show_report("Domestic Advisor", str(data.error))
        return
    native_interface.show_domestic(data, true)


func domestic_command(command: String) -> String:
    status.text = game.command(command)
    return status.text.get_slice("\n", 0)


func open_domestic_city(city_id: int) -> void:
    selected_city = city_id
    selected_resident = 0
    show_production()


func prompt_pending_research() -> void:
    var units: Dictionary = JSON.parse_string(game.unit_interface())
    if not units.get("research_needed", false):
        return
    var report: String = game.command("research prompt" if prompt_for_research() else "research automatic")
    if report.begins_with("Choose research"):
        show_research_prompt()


func apply_economy() -> void:
    var science = int($CanvasLayer/AdvisorPanel/ScienceRate.value)
    var luxury = int($CanvasLayer/AdvisorPanel/LuxuryRate.value)
    status.text = game.command("economy " + str(science) + " " + str(luxury))


func show_government() -> void:
    var options: OptionButton = $CanvasLayer/AdvisorPanel/GovernmentOptions
    options.clear()
    var data := domestic_data()
    if not data.has("error"):
        for government in data.governments:
            options.add_item(government[1], int(government[0]))
    advisor_report.text = game.command("government")
    show_economy()


func apply_government() -> void:
    var options = $CanvasLayer/AdvisorPanel/GovernmentOptions
    if options.selected < 0:
        return
    status.text = game.command("government " + options.get_item_text(options.selected))
    show_government()


func start_revolution() -> void:
    status.text = game.command("revolution")
    show_government()


func show_diplomacy(preferred := "") -> void:
    var options := $CanvasLayer/AdvisorPanel/ContactOptions as OptionButton
    if preferred.is_empty() and options.selected >= 0:
        preferred = str(options.get_item_metadata(options.selected))
    options.clear()
    var data: Dictionary = JSON.parse_string(game.advisor_interface("diplomacy", ""))
    if data.has("error"):
        native_interface.show_report("Diplomacy", str(data.error))
        return
    for contact in data.contacts:
        var relation := "War" if contact.at_war else "Peace"
        options.add_item("%s · %s" % [contact.name, relation])
        options.set_item_metadata(options.item_count - 1, contact.name)
        if contact.name == preferred:
            options.select(options.item_count - 1)
    show_advisor("contacts", false)
    options.visible = true
    $CanvasLayer/AdvisorPanel/DeclareWar.visible = true
    $CanvasLayer/AdvisorPanel/SignPeace.visible = true
    $CanvasLayer/AdvisorPanel/GrantPassage.visible = true
    native_interface.show_diplomacy(data)


func confirm_diplomatic_war(civilization: String, turn: int) -> void:
    var current: Dictionary = JSON.parse_string(game.unit_interface())
    if current.active and int(current.turn) == turn:
        declare_war(civilization)
    else:
        show_diplomacy(civilization)


func declare_war(civilization := "") -> void:
    var options = $CanvasLayer/AdvisorPanel/ContactOptions
    if civilization.is_empty():
        if options.selected < 0:
            return
        civilization = str(options.get_item_metadata(options.selected))
    status.text = game.command("war " + civilization)
    show_diplomacy(civilization)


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
    var offer := status.text
    show_advisor("contacts", false)
    advisor_report.text = offer
    native_interface.show_trade_offer()
    $CanvasLayer/AdvisorPanel/AcceptTrade.visible = true
    $CanvasLayer/AdvisorPanel/DeclineTrade.visible = true


func present_turn_events(message: String) -> void:
    var events: Array = JSON.parse_string(game.take_turn_notices())
    var heading := ""
    var map_notices: Array = []
    for event in events:
        var kind := str(event[0])
        if kind == "round":
            heading = str(event[1])
            continue
        turn_report_lines.append(str(event[1]))
        if kind == "military":
            turn_dialogs.append(event)
        elif kind == "map":
            map_notices.append(event)
    if not heading.is_empty():
        turn_report = heading
        turn_report_unread = not turn_report_lines.is_empty()
        if turn_report_unread:
            turn_report += "\n\n" + "\n".join(turn_report_lines)
        turn_report_lines.clear()
    if " proposed a trade; respond" in message:
        pending_trade_message = message
    var map := game.get_node("Map")
    if turn_dialogs.is_empty() and map_notices.is_empty() and pending_trade_message.is_empty() and not map.movement_playing():
        return
    presenting_turn = true
    refresh_unit_hud()
    while map.movement_playing():
        await get_tree().process_frame
        if not presenting_turn or not is_instance_valid(map):
            return
    for event in map_notices:
        show_map_notice(str(event[1]), map.tile_screen_position(int(event[4][0]), int(event[4][1])))
    show_next_turn_dialog()


func show_next_turn_dialog() -> void:
    if not turn_dialogs.is_empty():
        var event: Array = turn_dialogs.pop_front()
        if event[4] != null:
            game.get_node("Map").center_tile(int(event[4][0]), int(event[4][1]))
        native_interface.show_military_notice(event, show_next_turn_dialog)
        preview_audio("UI", "popups.info")
        return
    presenting_turn = false
    refresh_unit_hud()
    if not pending_trade_message.is_empty():
        status.text = pending_trade_message
        pending_trade_message = ""
        show_trade_offer()


func show_map_notice(message: String, tile_center: Vector2) -> Label:
    var notice := Label.new()
    notice.name = "MapNotice"
    notice.add_to_group("campaign_map_notices")
    notice.text = message
    notice.mouse_filter = Control.MOUSE_FILTER_IGNORE
    notice.add_theme_font_size_override("font_size", 12)
    notice.add_theme_color_override("font_color", Color.WHITE)
    var background := StyleBoxFlat.new()
    background.bg_color = Color("#1c1c1c99")
    background.set_content_margin_all(4)
    notice.add_theme_stylebox_override("normal", background)
    $CanvasLayer.add_child(notice)
    var viewport := get_viewport().get_visible_rect()
    notice.position = (tile_center - Vector2(notice.size.x / 2.0, 64.0)).clamp(
        viewport.position, (viewport.end - notice.size).max(viewport.position)
    )
    get_tree().create_timer(2.0).timeout.connect(notice.queue_free)
    return notice


func respond_to_trade(action: String) -> void:
    status.text = game.command("trade " + action)
    advisor_panel.visible = false
    present_turn_events(status.text)


func bind_combat_audio(map: Node) -> void:
    var cache := AudioStreamPlayer.new()
    cache.name = "CombatAudio"
    cache.set_script(preload("res://native/audio_playback.gd"))
    add_child(cache)
    audio_cache = cache
    cache.handle_main_window_close()
    title_music = AudioStreamPlayer.new()
    title_music.bus = "Music"
    add_child(title_music)
    preview_player = AudioStreamPlayer.new()
    add_child(preview_player)
    turn_ready_player = AudioStreamPlayer.new()
    turn_ready_player.bus = "UI"
    add_child(turn_ready_player)
    var catalog: Variant = JSON.parse_string(FileAccess.get_file_as_string("res://GameModes/civ3/audio.json"))
    if catalog is Dictionary:
        audio_catalog = catalog
    map.melee_sounds.connect(func(cues: Array):
        for cue in cues:
            var path: String = cue[0]
            var gain := randf_range(cue[3], cue[4])
            if gain <= 0.0 or not cache.cache_stream(path):
                continue
            var player := AudioStreamPlayer.new()
            player.bus = "Sfx"
            player.pitch_scale = maxf(0.01, randf_range(cue[1], cue[2]))
            player.volume_db = linear_to_db(gain)
            cache.add_child(player)
            player.finished.connect(func():
                cache.stop_stream(player)
                player.queue_free()
            )
            cache.play_cached(path, player)
    )
    map.stop_melee_sounds.connect(func():
        for player in cache.get_children():
            cache.stop_stream(player)
            player.queue_free()
    )


func _exit_tree() -> void:
    clear_playback()


func clear_playback() -> void:
    if not is_instance_valid(audio_cache):
        return
    for player in audio_cache.get_children():
        audio_cache.stop_stream(player)
    if is_instance_valid(title_music):
        audio_cache.stop_stream(title_music)
    if is_instance_valid(preview_player):
        audio_cache.stop_stream(preview_player)
    if is_instance_valid(turn_ready_player):
        audio_cache.stop_stream(turn_ready_player)
    audio_cache.clear_streams()


func show_ai_launch_error(message: String) -> void:
    var error := AcceptDialog.new()
    error.title = "Python Campaign"
    error.dialog_text = message
    add_child(error)
    error.confirmed.connect(error.queue_free)
    error.canceled.connect(error.queue_free)
    error.popup_centered()


func enable_python_gameplay() -> bool:
    var reference_root := OS.get_environment("OPENCIV3_REFERENCE_ROOT")
    if reference_root.is_empty():
        reference_root = OS.get_environment("OPENCIV3_CONFIG_ROOT")
    if reference_root.is_empty():
        reference_root = OS.get_executable_path().get_base_dir().path_join("reference")
    if not FileAccess.file_exists(reference_root.path_join("civ3_console/reference_host.py")):
        show_ai_launch_error("Use an OpenCiv3 installation with the reference engine to play in this mode.")
        return false
    var interpreter := OS.get_environment("OPENCIV3_REFERENCE_PYTHON")
    if interpreter.is_empty():
        var repository_python := reference_root.get_base_dir().path_join(".venv/bin/python")
        interpreter = repository_python if FileAccess.file_exists(repository_python) else "python3"
    if OS.execute(interpreter, ["-c", "import sys\nraise SystemExit(sys.version_info < (3, 13))"]) != 0:
        show_ai_launch_error("Python campaigns need Python 3.13 or newer. Set OPENCIV3_REFERENCE_PYTHON to its executable.")
        return false
    OS.set_environment("OPENCIV3_REFERENCE_PYTHON", interpreter)
    OS.set_environment("OPENCIV3_REFERENCE_ROOT", reference_root)
    if not OS.has_environment("OPENCIV3_HARBOR_TRADE"):
        OS.set_environment("OPENCIV3_HARBOR_TRADE", "1")
    if is_instance_valid(save_dialog):
        save_dialog.filters = PackedStringArray(["*.c7py ; OpenCiv3 saves"])
    if is_instance_valid(load_dialog):
        load_dialog.filters = PackedStringArray(["*.c7py ; OpenCiv3 saves"])
    return true


func enable_experimental_ai() -> void:
    if not enable_python_gameplay():
        return
    OS.set_environment("OPENCIV3_EXPERIMENTAL_AI", "1")
    OS.set_environment("OPENCIV3_AI_AGGRESSIVENESS", default_ai_aggressiveness())
    OS.set_environment("OPENCIV3_AI_MODE_CHOSEN", "1")
    experimental_ai = true


func show_ai_mode_picker() -> void:
    var chooser := ConfirmationDialog.new()
    chooser.name = "ExperimentalAIPrompt"
    chooser.title = "Choose AI Mode"
    chooser.dialog_text = "Play with Experimental AI and its new diplomacy rules?"
    chooser.get_ok_button().text = "Yes"
    chooser.get_cancel_button().text = "No"
    chooser.exclusive = true
    chooser.transient = true
    add_child(chooser)
    chooser.confirmed.connect(enable_experimental_ai)
    chooser.confirmed.connect(chooser.queue_free)
    chooser.canceled.connect(func():
        OS.set_environment("OPENCIV3_AI_MODE_CHOSEN", "1")
        chooser.queue_free()
    )
    chooser.popup_centered(Vector2i(430, 138))


func _ready() -> void:
    var arguments := OS.get_cmdline_user_args()
    var autoplay := arguments.has("--autopilot")
    preferences.load(PREFERENCES_FILE)
    if autoplay:
        enable_experimental_ai()
    elif arguments.has("--standard-ai"):
        OS.unset_environment("OPENCIV3_EXPERIMENTAL_AI")
    elif arguments.has("--experimental-ai") or OS.get_environment("OPENCIV3_EXPERIMENTAL_AI") == "1":
        enable_experimental_ai()
    for channel: String in PREFERENCES.CHANNELS:
        apply_audio_volume(channel, audio_volume(channel))
    for button in $CanvasLayer.find_children("*", "Button", true, false):
        button.add_theme_color_override("font_color", Color(0.85, 0.92, 1.0))
        button.add_theme_font_size_override("font_size", 18)
    $CanvasLayer/Civilization.clear()
    for civilization in CAMPAIGN_CIVILIZATIONS:
        $CanvasLayer/Civilization.add_item(civilization)
    $CanvasLayer/Civilization.select(0)
    $CanvasLayer/Difficulty.clear()
    for difficulty in CAMPAIGN_DIFFICULTIES:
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
    var configured: String = game.configured_save_directory()
    if not configured.is_empty():
        save_directory = configured.simplify_path()
    configure_classic_media()
    show_map_grid = bool(preferences.get_value("map", "grid", false))
    animate_units = bool(preferences.get_value("map", "animate_units", true))
    game.get_node("Map").set_map_overlays(show_map_grid, show_undiscovered_resources)
    game.get_node("Map").set_animations_enabled(animate_units)
    bind_combat_audio(game.get_node("Map"))
    build_native_hud()
    native_interface = Control.new()
    native_interface.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    native_interface.set_script(load("res://native/native_interface.gd"))
    native_interface.shell = self
    $CanvasLayer.add_child(native_interface)
    native_interface.visible = false
    native_interface.visibility_changed.connect(func():
        var map: Node = game.get_node("Map")
        if native_interface.visible and map.bombard_active():
            map.set_bombard_mode(false)
    )
    build_campaign_dialogs()
    map_context = preload("res://native/native_map_context.gd").new()
    map_context.name = "MapInteraction"
    map_context.shell = self
    add_child(map_context)
    var normal_launch := Array(arguments).all(func(argument): return argument in ["--native", "--experimental-ai", "--standard-ai", "--autopilot"])
    if arguments.size() <= 1 or normal_launch or autoplay or arguments.has("--menu-smoke") or arguments.has("--menu-load"):
        $CanvasLayer/MainMenu.visible = false
        $CanvasLayer.visible = false
        native_menu = preload("res://native/native_main_menu.tscn").instantiate()
        native_menu.shell = self
        add_child(native_menu)
        play_catalog_audio("menu.main_menu_1", title_music)
        status.text = "Native graphical mode"
        if autoplay and experimental_ai and not get_tree().has_meta("autopilot_launched"):
            get_tree().set_meta("autopilot_launched", true)
            native_menu.start_autopilot.call_deferred()
        if (normal_launch and not autoplay and not experimental_ai and not arguments.has("--standard-ai")
                and not OS.has_environment("OPENCIV3_AI_MODE_CHOSEN") and DisplayServer.get_name() != "headless"):
            show_ai_mode_picker()
    else:
        status.text = game.start_campaign()
    $CanvasLayer/MainMenu/StartMenu.pressed.connect(start_menu_game)
    $CanvasLayer/MainMenu/LoadMenu.pressed.connect(load_menu_game)
    $CanvasLayer/MainMenu/QuitMenu.pressed.connect(quit_game)
    $CanvasLayer/RunTurns.pressed.connect(func(): turns_remaining = 10)
    $CanvasLayer/PauseTurns.pressed.connect(func():
        turns_remaining = 0 if turns_remaining > 0 else 10
    )
    $CanvasLayer/EndTurn.pressed.connect(end_turn)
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
    $CanvasLayer/VictoryAdvisor.pressed.connect(show_victory)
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
    $CanvasLayer/SaveGame.pressed.connect(func(): status.text = game.save_game(campaign_save_path()))
    $CanvasLayer/LoadGame.pressed.connect(func():
        selected_city = 0
        selected_resident = 0
        status.text = game.load_game(campaign_save_path())
    )
    if OS.get_cmdline_user_args().has("--save"):
        status.text = game.command("produce " + str(selected_city) + " Warrior")
        status.text = game.save_game("user://openciv3-native.c7native")
    if OS.get_cmdline_user_args().has("--load"):
        status.text = game.load_game("user://openciv3-native.c7native")
    if OS.get_cmdline_user_args().has("--advisors"):
        show_advisor("research")
        show_advisor("economy", false)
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
        show_native_hud()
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
        show_advisor("economy", false)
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
        select_production_menu_row(0)
        print("UNIT_CHOICE " + game.city_interface(selected_city))
        city_data = JSON.parse_string(game.city_interface(selected_city))
        native_interface.show_production_menu(city_data)
        select_production_menu_row(4)
        print("BUILDING_CHOICE " + game.city_interface(selected_city))
        city_data = JSON.parse_string(game.city_interface(selected_city))
        native_interface.show_production_menu(city_data)
        select_production_menu_row(5)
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
