extends Node

func _ready() -> void:
    if not OS.get_cmdline_user_args().has("--native"):
        _activate_python()

func _activate_python() -> void:
    set_script(load("res://GlobalSingleton.py"))
    _ready()
