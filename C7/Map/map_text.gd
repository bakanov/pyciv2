extends Label

# Keep the Font resource on the Godot side of the Python binding.
@onready var font := get_theme_font("font")
@onready var map := get_parent() as CanvasItem


func text_width(text: String, size: int) -> float:
    return font.get_string_size(text, HORIZONTAL_ALIGNMENT_LEFT, -1, size).x


func draw_map_text(text: String, position: Vector2, width: float, size: int, color: Color) -> void:
    font.draw_string(map.get_canvas_item(), position, text, HORIZONTAL_ALIGNMENT_CENTER, width, size, color)


func draw_centered_text(text: String, position: Vector2, size: int, color: Color, center_vertically: bool) -> void:
    position.x -= text_width(text, size) / 2
    if center_vertically:
        position.y += (font.get_ascent(size) - font.get_descent(size)) / 2
    font.draw_string(map.get_canvas_item(), position, text, HORIZONTAL_ALIGNMENT_LEFT, -1, size, color)


func draw_city_tile_shade(center: Vector2, scale: float) -> void:
    var half_tile := Vector2(64, 32) * scale
    map.draw_colored_polygon(PackedVector2Array([
        center - Vector2(half_tile.x, 0), center - Vector2(0, half_tile.y),
        center + Vector2(half_tile.x, 0), center + Vector2(0, half_tile.y),
    ]), Color(0.055, 0.045, 0.025, 0.3))
