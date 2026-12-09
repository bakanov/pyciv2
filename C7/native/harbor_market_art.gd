extends RefCounted
## Compact illustrations for inventory tiles. Use the campaign's own resource sheet
## when it is available. The painted symbols also work without classic media.

const SYMBOLS = preload("res://native/harbor_cargo_symbols.gd")
var interface: Control
var _tiles: Dictionary = {}


func _init(owner: Control) -> void:
    interface = owner


static func box(fill: String, edge: String, inset := 4, radius := 3) -> StyleBoxFlat:
    var style := StyleBoxFlat.new()
    style.bg_color = Color(fill)
    style.border_color = Color(edge)
    style.set_border_width_all(1)
    style.set_corner_radius_all(radius)
    style.set_content_margin_all(inset)
    return style


static func stamp(body: String) -> Image:
    var image := Image.new()
    var code := '<svg xmlns="http://www.w3.org/2000/svg" width="72" height="55" viewBox="0 0 72 55">' + body + '</svg>'
    image.load_svg_from_string(code)
    return image


static func scale_seal() -> Texture2D:
    return ImageTexture.create_from_image(stamp('''
    <path d="M37 1l17 9 6 16-6 17-17 10-17-10-6-17 6-16z" fill="#533028" stroke="#d7a663" stroke-width="2"/>
    <circle cx="37" cy="27" r="20" fill="#71382c" stroke="#af7942"/>
    <g fill="none" stroke="#f6ce83" stroke-linecap="round" stroke-linejoin="round">
      <path d="M37 11v29m-8 0h16m-12-3h8M23 18l27-3" stroke-width="2.4"/>
      <path d="M24 18l-5 12h10zm24-2l-5 12h10z" stroke-width="1.2"/>
      <path d="M18 30q5 9 12 0zm24-2q5 9 12 0z" fill="#d79c49"/>
    </g><circle cx="37" cy="15.7" r="2.7" fill="#f3cf86"/>
    '''))


static func symbol(good: String) -> Image:
    var pattern: String = SYMBOLS.drawing(good)
    if not pattern.is_empty():
        return stamp(pattern)
    match good.to_lower():
        "food", "grain", "wheat":
            pattern = '''<g fill="#e0b85d" stroke="#6c4823" stroke-linejoin="round">
            <path d="M28 46l15-36m-7 32l14-28" fill="none" stroke="#f1ca74" stroke-width="2"/>
            <path d="M34 33Q22 26 25 19q8 3 10 12m2-6q-8-7-6-14 8 4 7 11m2-7q-2-9 4-13 3 6-1 13m-4 9q1-10 12-10-1 7-12 10m-5 11q1-9 12-10-2 8-12 10m6 6q0-9 11-11-2 7-11 11z"/></g>'''
        "wines", "wine":
            pattern = '''<g stroke="#c49a69" stroke-width="1.3"><path d="M23 14l20-4q10 10 9 25l-21 8q-8-8-8-29z" fill="#925e36"/>
            <path d="M26 16l17-4m-13 8l17-5m-16 12l18-6m-15 14l17-7" fill="none"/>
            <ellipse cx="26" cy="29" rx="8" ry="15" transform="rotate(-16 26 29)" fill="#64432f"/>
            <path d="M31 13q10 11 8 26m1-28q10 11 9 25" stroke="#bec2bd" stroke-width="3" fill="none"/></g>'''
        "iron":
            pattern = '''<g stroke="#463d33" stroke-width="1.4" stroke-linejoin="round">
            <path d="M12 35l8-13 13 1 7 13-16 6z" fill="#8a9799"/><path d="M20 22l6 9 7-8m-7 8l-2 11" fill="none"/>
            <path d="M30 28l5-13 11-4 10 14-9 11z" fill="#bac4bc"/><path d="M35 15l7 7 4-11m-4 11l5 14 9-11" fill="none"/>
            <path d="M36 40l4-11 11-4 12 10-8 9z" fill="#81847b"/><path d="M40 29l8 7 3-11m-3 11l7 8" fill="none"/></g>'''
        "horses", "horse":
            pattern = '''<path d="M22 44q14-12 14-22l-9 6-11-3 2-6 14-9 2-6 4 5 5-6 1 6q15 6 12 26l-3 10z" fill="#b38358" stroke="#5d402c" stroke-width="2"/>
            <path d="M42 11q12 8 8 23m-6-22q14 2 14 16m-23-8l-8 5-8-1" fill="none" stroke="#795439" stroke-width="2"/>
            <circle cx="32.5" cy="16.5" r="1.4" fill="#2c251e"/>'''
        _:
            pattern = '''<g stroke="#75522e" stroke-width="1.5" stroke-linejoin="round">
            <path d="M15 19l21-7 21 9-21 9z" fill="#cd9b5b"/><path d="M15 19l21 11v15L15 34z" fill="#a37648"/>
            <path d="M36 30l21-9v16l-21 8z" fill="#ba8a55"/><path d="M24 16l21 10v15m-20-18v15m-9-17 19 21m2-12 18 5" fill="none"/></g>'''
    return stamp(pattern)


func tile(row: Dictionary) -> Texture2D:
    var good := str(row.get("good", row.get("icon", "Goods")))
    var number := int(row.get("resource_icon", -1)) if row.get("resource_icon") != null else -1
    var key := "%s/%d" % [good, number]
    if _tiles.has(key):
        return _tiles[key]
    var bg := stamp('''<defs><linearGradient id="t" x2="0.8" y2="1"><stop stop-color="#4e4133"/><stop offset="1" stop-color="#302a25"/></linearGradient></defs>
    <rect x="1.5" y="1.5" width="69" height="52" rx="3" fill="url(#t)" stroke="#816b4c"/>
    <path d="M4 13V4h10m44 0h10v9M4 42v9h10m44 0h10v-9" fill="none" stroke="#bb965a"/>
    <path d="M5 48L52 4m-31 45L66 7" fill="none" stroke="#c9ab7f" stroke-opacity=".065"/>''')
    var draw := symbol(good)
    if is_instance_valid(interface) and number >= 0:
        var texture: Texture2D = interface.campaign_texture("Art/resources.pcx", Rect2(number % 6 * 50,
                floori(number / 6.0) * 50, 50, 50))
        if texture != null:
            var raw := texture.get_image()
            var used := raw.get_used_rect()
            if used.has_area():
                draw = raw.get_region(used)
                var factor := minf(54.0 / draw.get_width(), 40.0 / draw.get_height())
                draw.resize(maxi(1, roundi(draw.get_width() * factor)), maxi(1, roundi(draw.get_height() * factor)),
                    Image.INTERPOLATE_NEAREST)
    draw.convert(Image.FORMAT_RGBA8)
    bg.blend_rect(draw, Rect2i(Vector2i.ZERO, draw.get_size()), (bg.get_size() - draw.get_size()) / 2)
    var result := ImageTexture.create_from_image(bg)
    _tiles[key] = result
    return result
