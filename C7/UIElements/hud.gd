extends CanvasLayer


func _ready() -> void:
    for row in [$Bar, $Units]:
        for child in row.get_children():
            if child is Button and not child is OptionButton:
                child.gui_input.connect(_release_action_focus.bind(child))


func _release_action_focus(event: InputEvent, button: Button) -> void:
    # Keep arrow-key orders available after mouse interaction with the map HUD.
    if event is InputEventMouseButton and event.button_index == MOUSE_BUTTON_LEFT and not event.pressed:
        button.release_focus.call_deferred()


func game_dialog_visible() -> bool:
    for child in get_parent().get_children():
        if child is Window and child.visible:
            return true
    return false


func get_or_create_panel(panel_name: String, scene_path: String) -> Control:
    var panel := get_node_or_null(NodePath(panel_name)) as Control
    if panel == null:
        # Keep the scene resource in Godot and give Python only the live node.
        var scene := load(scene_path) as PackedScene
        panel = scene.instantiate() as Control
        panel.name = panel_name
        add_child(panel)
    return panel


func show_map_notice(message: String, tile_center: Vector2) -> void:
    var notice := Label.new()
    notice.name = "MapNotice"
    notice.text = message
    notice.mouse_filter = Control.MOUSE_FILTER_IGNORE
    notice.z_index = 3
    notice.add_theme_font_size_override("font_size", 12)
    notice.add_theme_color_override("font_color", Color.WHITE)
    var style := StyleBoxFlat.new()
    style.bg_color = Color.html("1c1c1c99")
    style.content_margin_left = 5
    style.content_margin_right = 5
    style.content_margin_top = 2
    style.content_margin_bottom = 2
    notice.add_theme_stylebox_override("normal", style)
    add_child(notice)
    var viewport := get_viewport().get_visible_rect()
    notice.position = (tile_center - Vector2(notice.size.x / 2, 64)).clamp(
        viewport.position, (viewport.end - notice.size).max(viewport.position)
    )
    get_tree().create_timer(2.0).timeout.connect(notice.queue_free)
