extends Node2D

var animation := SpriteFrames.new()
var cursors: Array[AnimatedSprite2D] = []


func add_frame_texture(texture: Texture2D) -> void:
    animation.add_frame("default", texture, 0.5)


func show_cursors(count: int) -> void:
    while cursors.size() < count:
        var cursor := AnimatedSprite2D.new()
        if cursors.is_empty():
            cursor.name = "SelectionCursor"
        cursor.sprite_frames = animation
        add_child(cursor)
        cursor.play()
        cursors.append(cursor)
    for index in range(cursors.size()):
        cursors[index].visible = index < count


func place_cursor(index: int, x: float, y: float, zoom: float) -> void:
    var cursor := cursors[index]
    cursor.position = Vector2(x, y)
    cursor.scale = Vector2(zoom, zoom)
