extends PanelContainer

const OFFER_SECONDS := 3.0
const FORECAST_SECONDS := 8.0
const RESULT_SECONDS := 0.65
const TURN_INTERVAL_MS := 500
const MAX_PLAYBACK_MS := 2200

var shell: Node
var civilization: String
var title: Label
var details: Label
var next_turn_at: int


func _ready() -> void:
    name = "Autopilot"
    mouse_filter = Control.MOUSE_FILTER_IGNORE
    set_anchors_and_offsets_preset(Control.PRESET_CENTER_TOP)
    offset_left = -247
    offset_right = 247
    offset_top = 20
    var background := StyleBoxFlat.new()
    background.bg_color = Color("#171e20f3")
    background.border_color = Color("#b7a16d")
    background.set_border_width_all(1)
    background.set_corner_radius_all(7)
    background.set_content_margin_all(15)
    add_theme_stylebox_override("panel", background)
    var rows := VBoxContainer.new()
    rows.mouse_filter = Control.MOUSE_FILTER_IGNORE
    rows.add_theme_constant_override("separation", 6)
    add_child(rows)
    title = Label.new()
    title.add_theme_font_size_override("font_size", 17)
    title.add_theme_color_override("font_color", Color("#f3d996"))
    rows.add_child(title)
    details = Label.new()
    details.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
    details.add_theme_font_size_override("font_size", 16)
    details.add_theme_color_override("font_color", Color("#fff9e9"))
    rows.add_child(details)
    hide()
    next_turn_at = Time.get_ticks_msec() + TURN_INTERVAL_MS


func _process(_delta: float) -> void:
    if (Time.get_ticks_msec() >= next_turn_at and shell.unit_data.get("observer_ready", false)
            and not shell.presenting_turn and not shell.native_interface.visible and not shell.campaign_dialog_visible()):
        play_turn()


func show_event(heading: String, message: String) -> void:
    title.text = heading
    details.text = message
    size.y = 0
    show()


func play_turn() -> void:
    shell.presenting_turn = true
    var report: String = shell.game.command("end interactive")
    if report.begins_with("Native command error"):
        set_process(false)
        shell.presenting_turn = false
        push_error(report)
        show_event("Autopilot stopped", report)
        return
    var events: Array = JSON.parse_string(shell.game.take_turn_notices())
    var offers: Array[String] = []
    var forecasts: Array[String] = []
    var news: Array[String] = []
    var focus: Variant = null
    for event in events:
        match event[0]:
            "negotiation":
                offers.append(str(event[1]))
            "war_forecast":
                forecasts.append(str(event[1]))
            "military", "world":
                news.append(str(event[1]))
                if focus == null and event[4] != null:
                    focus = event[4]
    var map: Node = shell.game.get_node("Map")
    var deadline := Time.get_ticks_msec() + MAX_PLAYBACK_MS
    while map.movement_playing() and Time.get_ticks_msec() < deadline:
        await get_tree().process_frame
    if map.movement_playing():
        map.finish_movement()
    if not news.is_empty():
        if focus != null:
            map.center_tile(int(focus[0]), int(focus[1]))
        var summary := "\n".join(news.slice(0, 3))
        if news.size() > 3:
            summary += "\n%d more events" % (news.size() - 3)
        show_event("World events", summary)
        await get_tree().create_timer(1.7).timeout
    for forecast in forecasts:
        show_event("War forecast", forecast)
        await get_tree().create_timer(FORECAST_SECONDS).timeout
    for offer in offers:
        show_event("Negotiating", offer)
        print("Autopilot offer at %d ms\n%s" % [Time.get_ticks_msec(), offer])
        await get_tree().create_timer(OFFER_SECONDS).timeout
        show_event("Agreement accepted", offer)
        print("Autopilot agreement accepted at %d ms" % Time.get_ticks_msec())
        await get_tree().create_timer(RESULT_SECONDS).timeout
    hide()
    next_turn_at = Time.get_ticks_msec() + TURN_INTERVAL_MS
    shell.presenting_turn = false
    shell.refresh_unit_hud()
    print("Autopilot turn %d complete" % int(shell.unit_data.get("turn", -1)))
