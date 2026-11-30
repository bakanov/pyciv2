extends Node

func _ready() -> void:
    if not OS.get_cmdline_user_args().has("--native"):
        set_script(load("res://Audio/AudioManager.py"))
        call("_ready")
