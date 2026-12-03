extends Control


func show_tile(tile_center: Vector2, camera_zoom: float, terrain: String, overlay: String,
        resource: String, yields: String, notes: String) -> Vector2:
    var background := $Box/Background as TextureRect
    var frame_size := background.texture.get_size() if background.texture != null else Vector2(196, 173)
    background.size = frame_size
    $Box/Close.position.x = frame_size.x - 25
    $Box/Yields.position.x = frame_size.x / 2 + 26
    $Box/Terrain.size.x = $Box/Yields.position.x - $Box/Terrain.position.x - 2
    $Box/Unknown.size.x = frame_size.x - 32

    var known := not yields.is_empty()
    $Box/Terrain.text = "\n".join([terrain, overlay, resource])
    $Box/Terrain.tooltip_text = $Box/Terrain.text.strip_edges()
    $Box/Terrain.visible = known
    $Box/Yields.text = yields
    $Box/Yields.visible = known
    $Box/Unknown.visible = not known

    var details := $Box/Details as PanelContainer
    var detail_text := $Box/Details/Text as RichTextLabel
    detail_text.size.x = frame_size.x - 12
    detail_text.text = notes
    details.visible = not notes.is_empty()
    details.size = Vector2(frame_size.x, clampi(detail_text.get_content_height() + 10, 28, 110))
    detail_text.scroll_to_line(0)
    var content_size := frame_size
    if details.visible:
        content_size.y += details.size.y

    var zoom := minf(camera_zoom, minf(size.x / content_size.x, size.y / content_size.y))
    var box := $Box as Control
    box.size = content_size
    box.scale = Vector2.ONE * zoom
    var terrain_offset := (frame_size / 2 - Vector2(0, 32)) * zoom
    var anchor := tile_center - terrain_offset
    box.position = anchor.clamp(Vector2.ZERO, (size - content_size * zoom).max(Vector2.ZERO))
    show()
    return box.position + terrain_offset


func _gui_input(event: InputEvent) -> void:
    if event is InputEventMouseButton and not event.pressed:
        if event.button_index in [MOUSE_BUTTON_LEFT, MOUSE_BUTTON_RIGHT, MOUSE_BUTTON_MIDDLE]:
            accept_event()
            hide()


func _unhandled_input(event: InputEvent) -> void:
    if visible:
        get_viewport().set_input_as_handled()
        if event.is_action_pressed("ui_cancel"):
            hide()
