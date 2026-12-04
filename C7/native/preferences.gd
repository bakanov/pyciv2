extends Control

signal closed

const MENU_FRAME = preload("res://native/menu_frame.gd")
const CHANNELS := {
    "Master": "Master",
    "Music": "Music",
    "Sfx": "Sound Effects",
    "UI": "Interface",
    "Ambience": "Ambience",
}
const SAMPLE := {
    "Sfx": "extra.warrior.victory",
    "UI": "buttons.button_1",
    "Ambience": "ambience.oriole",
}
const AGGRESSIVENESS_LEVELS := {
    "less": "Less aggressive",
    "balanced": "Balanced",
    "more": "More aggressive",
}

var shell: Node
var in_campaign := false
var frame: CenterContainer
var dragging: Dictionary = {}


func _ready() -> void:
    set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    var shade := ColorRect.new()
    add_child(shade)
    shade.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    shade.color = Color(0.06, 0.05, 0.03, 0.75)
    frame = MENU_FRAME.new()
    add_child(frame)
    frame.build("Preferences", 470.0)
    frame.body.add_child(frame.label("Game", 18))
    if shell.experimental_ai:
        aggressiveness_row()
    var research := CheckButton.new()
    research.name = "ResearchPrompts"
    research.text = "Prompt for research"
    research.button_pressed = shell.prompt_for_research()
    frame.style_button(research)
    frame.body.add_child(research)
    research.toggled.connect(func(enabled: bool): shell.set_preference("game", "prompt_for_research", enabled))
    var saves := SpinBox.new()
    saves.name = "AutosaveCount"
    saves.min_value = 0
    saves.max_value = 99
    saves.step = 1
    saves.value = shell.autosave_count()
    var save_row := HBoxContainer.new()
    frame.body.add_child(save_row)
    var caption: Label = frame.label("Recent autosaves to keep")
    caption.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    save_row.add_child(caption)
    save_row.add_child(saves)
    saves.value_changed.connect(func(value: float): shell.set_preference("game", "autosave_count", int(value)))
    frame.body.add_child(frame.label("The initial turn is kept separately. Set 0 to keep only that save.", 13))
    frame.body.add_child(frame.label("Audio", 18))
    for channel: String in CHANNELS:
        volume_row(channel, CHANNELS[channel])
    frame.action(frame.footer, "Close", close)


func aggressiveness_row() -> void:
    var row := HBoxContainer.new()
    frame.body.add_child(row)
    var label: Label = frame.label("AI aggressiveness")
    label.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    row.add_child(label)

    var control := OptionButton.new()
    control.name = "AIAggressiveness"
    var levels := AGGRESSIVENESS_LEVELS.keys()
    for level: String in levels:
        control.add_item(AGGRESSIVENESS_LEVELS[level])
    var state: Dictionary = shell.ai_aggressiveness(in_campaign)
    var selected := levels.find(state.get("level", "balanced"))
    control.select(selected if selected >= 0 else levels.find("balanced"))
    control.disabled = not state.get("editable", false)
    control.tooltip_text = str(state.get("error", "Change how readily rivals start or sponsor wars."
        if not control.disabled else "Change AI aggressiveness during your turn."))
    frame.style_button(control)
    row.add_child(control)
    control.item_selected.connect(func(index: int):
        var response: Dictionary = shell.ai_aggressiveness(in_campaign, levels[index])
        if response.has("error"):
            control.select(levels.find(state.get("level", "balanced")))
            control.tooltip_text = str(response["error"])
        else:
            state.merge(response, true)
    )


func volume_row(channel: String, caption: String) -> void:
    var row := HBoxContainer.new()
    frame.body.add_child(row)
    var text: Label = frame.label(caption)
    text.custom_minimum_size.x = 130
    row.add_child(text)
    var slider := HSlider.new()
    slider.name = channel + "Volume"
    slider.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    slider.max_value = 100
    slider.step = 1
    slider.value = shell.audio_volume(channel)
    row.add_child(slider)
    var value: Label = frame.label(volume_text(int(slider.value)), 14)
    value.custom_minimum_size.x = 48
    row.add_child(value)
    slider.value_changed.connect(func(percent: float):
        value.text = volume_text(int(percent))
        shell.apply_audio_volume(channel, int(percent))
        if not dragging.has(channel):
            shell.set_preference("audio", channel, int(percent))
    )
    slider.drag_started.connect(func(): dragging[channel] = true)
    slider.drag_ended.connect(func(changed: bool):
        dragging.erase(channel)
        if changed:
            shell.set_preference("audio", channel, int(slider.value))
            if SAMPLE.has(channel):
                shell.preview_audio(channel, SAMPLE[channel])
    )


func volume_text(value: int) -> String:
    return "%d%%" % value if value > 0 else "Off"


func close() -> void:
    closed.emit()
    queue_free()
