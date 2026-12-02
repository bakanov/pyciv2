extends Node

## Keep the PackedScene reference in Godot so it is released with the setup scene.
@export var choice: PackedScene

func instantiate_choice() -> Control:
    return choice.instantiate() as Control
