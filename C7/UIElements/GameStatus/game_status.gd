extends Control

signal turn_indicator_flashed

@onready var _next_turn: TextureButton = $NextTurn
@onready var _blink: Timer = $Blink
var _turn_off: Texture2D
var _turn_on: Texture2D
var _turn_blink: Texture2D


func set_turn_art(off: Texture2D, on: Texture2D, blink: Texture2D) -> void:
    _turn_off = off
    _turn_on = on
    _turn_blink = blink
    _next_turn.texture_normal = off
    _next_turn.texture_disabled = off
    _next_turn.texture_hover = on
    _next_turn.texture_pressed = on


func set_turn_state(can_end: bool, ready: bool, unit_selected: bool) -> void:
    _next_turn.disabled = not can_end
    $Inspect.disabled = not (ready or unit_selected)
    $Hint.visible = ready
    if ready and _blink.is_stopped():
        _next_turn.texture_normal = _turn_on
        _blink.start()
    elif not ready:
        _blink.stop()
        _next_turn.texture_normal = _turn_off


func toggle_turn_light() -> void:
    if _next_turn.texture_normal == _turn_on:
        _next_turn.texture_normal = _turn_blink
        turn_indicator_flashed.emit()
    else:
        _next_turn.texture_normal = _turn_on


func show_unit(summary: String, base: Texture2D, clothing: Texture2D, tint: Color) -> void:
    $Unit/Text.text = summary
    $Unit/Picture.texture = base
    $Unit/Clothing.texture = clothing
    $Unit/Clothing.self_modulate = tint
    $Inspect.tooltip_text = summary + "\nClick to center on this unit"
    $Unit.show()


func clear_unit() -> void:
    $Unit.hide()
    $Unit/Picture.texture = null
    $Unit/Clothing.texture = null
    $Inspect.tooltip_text = "End Turn"
