extends VBoxContainer

const PAGES := ["credit", "ledger", "markets", "warehouse", "recruitment"]
const CAPTIONS := ["Credit desk", "Ledger", "My markets", "Warehouse", "Recruit units"]
const SEA_INK := Color("#21434a")
const PALE_INK := Color("#f6e8c8")
const INK := Color("#392919")


class CargoMark extends Control:
    func _ready() -> void:
        custom_minimum_size = Vector2(57, 48)
        mouse_filter = Control.MOUSE_FILTER_IGNORE

    func _draw() -> void:
        var anchor := Vector2(28, 22)
        var gold := Color("#e8bf79")
        draw_arc(anchor - Vector2(0, 10), 3.8, 0.0, TAU, 22, gold, 2.0, true)
        draw_line(anchor - Vector2(0, 6), anchor + Vector2(0, 16), gold, 2.4, true)
        draw_line(anchor - Vector2(6, 2), anchor + Vector2(6, -2), gold, 2.0, true)
        draw_arc(anchor + Vector2(0, 5), 11.0, 0.0, PI, 24, gold, 2.1, true)
        draw_polyline(PackedVector2Array([anchor + Vector2(-14, 9), anchor + Vector2(-11, 5), anchor + Vector2(-7, 7)]), gold, 2.0, true)
        draw_polyline(PackedVector2Array([anchor + Vector2(14, 9), anchor + Vector2(11, 5), anchor + Vector2(7, 7)]), gold, 2.0, true)


var _menu: CenterContainer
var _query: Callable
var _state_changed: Callable
var _tab: OptionButton
var _destination: OptionButton
var _goods: OptionButton
var _hint: Label
var _more: Button
var _breakdown: Label
var _quotes: ItemList
var _detail: Label
var _caption: Label
var _balance: Label
var _notice: Label
var _commit: Button
var _ledger_button: Button
var _switch_desk: Callable
var _unit_icon: Callable
var _venue := -1
var _rows: Array = []
var _editable := false
var _all_rows: Array = []
var _status := ""
var _last_city := -1


func build(menu: CenterContainer, query: Callable, state_changed: Callable, initial_city: int,
        initial_page: String, switch_desk: Callable, venue: int, unit_icon: Callable) -> void:
    name = "HarborExchange"
    _menu = menu
    _query = query
    _state_changed = state_changed
    _switch_desk = switch_desk
    _unit_icon = unit_icon
    _venue = venue
    _last_city = initial_city
    add_theme_constant_override("separation", 7)

    var banner := PanelContainer.new()
    var cloth := StyleBoxFlat.new()
    cloth.bg_color = SEA_INK
    cloth.border_color = Color("#477078")
    cloth.set_border_width_all(1)
    cloth.set_corner_radius_all(4)
    banner.add_theme_stylebox_override("panel", cloth)
    add_child(banner)
    var masthead := HBoxContainer.new()
    masthead.add_theme_constant_override("separation", 3)
    banner.add_child(masthead)
    masthead.add_child(CargoMark.new())
    var desk := VBoxContainer.new()
    desk.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    desk.alignment = BoxContainer.ALIGNMENT_CENTER
    masthead.add_child(desk)
    _caption = _menu.label("", 18)
    _caption.add_theme_color_override("font_color", PALE_INK)
    desk.add_child(_caption)
    _balance = _menu.label("", 14)
    _balance.add_theme_color_override("font_color", PALE_INK)
    desk.add_child(_balance)

    var controls := HBoxContainer.new()
    controls.add_theme_constant_override("separation", 12)
    add_child(controls)
    _tab = OptionButton.new()
    _tab.name = "ExchangePage"
    _tab.tooltip_text = "Trade desk"
    for caption in CAPTIONS:
        _tab.add_item(caption)
    controls.add_child(_tab)
    _destination = OptionButton.new()
    _destination.name = "Destination"
    _destination.custom_minimum_size.x = 150
    _destination.fit_to_longest_item = false
    _destination.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    _destination.tooltip_text = "Receiving city"
    controls.add_child(_destination)
    _goods = OptionButton.new()
    _goods.name = "TradeGoods"
    _goods.fit_to_longest_item = false
    _goods.custom_minimum_size.x = 130
    _goods.tooltip_text = "Compare quotes for the same item"
    controls.add_child(_goods)
    _tab.select(maxi(0, PAGES.find(initial_page)))
    for picker: OptionButton in [_tab, _destination, _goods]:
        _menu.style_button(picker)
        picker.custom_minimum_size.y = 34
    _hint = _menu.label("", 14)
    _hint.name = "DeskGuide"
    add_child(_hint)
    _tab.item_selected.connect(func(_index: int):
        _goods.clear()
        load_quotes(_last_city if PAGES[_tab.selected] in ["warehouse", "recruitment"] else -1))
    _goods.item_selected.connect(func(_index: int): filter_rows())
    _destination.item_selected.connect(func(_index: int): load_quotes(selected_city()))

    _quotes = ItemList.new()
    _quotes.name = "Quotes"
    _quotes.custom_minimum_size = Vector2(0, 144)
    _quotes.auto_height = false
    _quotes.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    _quotes.add_theme_font_size_override("font_size", 15)
    var ledger := StyleBoxFlat.new()
    ledger.bg_color = Color("#fbf3de")
    ledger.border_color = Color("#c7b18b")
    ledger.set_border_width_all(1)
    ledger.set_content_margin_all(7)
    _quotes.add_theme_stylebox_override("panel", ledger)
    _quotes.add_theme_color_override("font_color", INK)
    _quotes.add_theme_color_override("font_selected_color", Color("#fff4d6"))
    var selection := StyleBoxFlat.new()
    selection.bg_color = Color("#365c61")
    selection.set_border_width_all(0)
    _quotes.add_theme_stylebox_override("selected", selection)
    _quotes.add_theme_stylebox_override("selected_focus", selection)
    add_child(_quotes)
    _quotes.item_selected.connect(select_quote)
    _quotes.gui_input.connect(quote_key)

    _detail = _menu.label("", 14)
    _detail.name = "QuoteDetails"
    _detail.custom_minimum_size.y = 68
    add_child(_detail)
    _more = Button.new()
    _more.name = "PriceBreakdown"
    _more.toggle_mode = true
    _more.size_flags_horizontal = Control.SIZE_SHRINK_BEGIN
    _menu.style_button(_more)
    _more.add_theme_color_override("font_hover_pressed_color", INK)
    add_child(_more)
    _breakdown = _menu.label("", 14)
    _breakdown.name = "RouteAndPrice"
    add_child(_breakdown)
    _more.toggled.connect(func(on: bool): show_breakdown(on))
    _notice = _menu.label("", 14)
    _notice.name = "ExchangeNotice"
    add_child(_notice)
    _commit = _menu.action(_menu.footer, "Confirm", confirm_trade)
    _ledger_button = _menu.action(_menu.footer, "Back to market", func(): _switch_desk.call("shop", _last_city, _venue))
    _ledger_button.name = "BackToMarket"
    _menu.bind_cancel(_ledger_button)
    _commit.name = "ClearTrade"
    _commit.disabled = true
    load_quotes(initial_city)
    _tab.grab_focus.call_deferred()


func load_quotes(city_id: int, token := "") -> void:
    var page: String = PAGES[_tab.selected]
    var response: Variant = JSON.parse_string(_query.call(JSON.stringify({
        "page": page, "city": city_id, "accept": token,
    })))
    if not response is Dictionary or response.has("error"):
        var message := "The Harbor Exchange is unavailable."
        if response is Dictionary:
            message = str(response.get("error", message))
        if not token.is_empty():
            load_quotes(city_id)
        else:
            _rows.clear()
            _all_rows.clear()
            _quotes.clear()
            _detail.text = ""
            _more.hide()
            _breakdown.hide()
            _destination.hide()
            _goods.hide()
            _commit.disabled = true
        _notice.text = message
        _notice.show()
        return
    _editable = bool(response.get("editable", false))
    var title := "Merchant charter" if response.get("merchant", false) else "Commercial desk"
    _caption.text = "%s  ·  %d gold in treasury" % [title, int(response.treasury)]
    _balance.text = "Markets %d  ·  Harbors %d  ·  Fees earned %d gold  ·  Resales earned %d gold" % [
        int(response.markets), int(response.harbors), int(response.market_receipts), int(response.resale_margin)]
    _destination.clear()
    if page not in ["warehouse", "recruitment"]: _destination.add_item("All receiving cities", 0)
    _destination.tooltip_text = "Choose the arrival harbor" if page == "recruitment" else "Receiving city"
    var sites: Array = response.get("sites", [])
    _destination.visible = sites.size() > 1
    var active_city := int(response.get(page + "_city", city_id))
    for city: Dictionary in sites:
        _destination.add_item(str(city.name), int(city.id) + 1)
        if int(city.id) == active_city:
            _destination.select(_destination.item_count - 1)
    if page in ["warehouse", "recruitment"] and selected_city() >= 0:
        _last_city = selected_city()
    var old_group := _goods.get_item_text(_goods.selected) if _goods.selected > 0 else ""
    _all_rows = response.get("rows", [])
    var groups: Array[String] = []
    for row: Dictionary in _all_rows:
        var group := str(row.get("group", ""))
        if not group.is_empty() and not groups.has(group):
            groups.append(group)
    groups.sort()
    _goods.clear()
    _goods.add_item("All units" if page == "recruitment" else "All goods")
    for group in groups:
        _goods.add_item(group)
        if group == old_group:
            _goods.select(_goods.item_count - 1)
    _goods.visible = groups.size() > 1
    _status = str(response.get("status", ""))
    if not _editable:
        _status = "Viewing only. Clear trades during your turn. " + _status
    _notice.text = str(response.get("notice", ""))
    _notice.visible = not _notice.text.is_empty()
    filter_rows()
    if not token.is_empty() and not _notice.text.is_empty():
        # A second click at the same spot must never confirm the next quote.
        if not _rows.is_empty():
            _quotes.deselect_all()
            _commit.disabled = true
            _commit.text = "Select a quote"
            _detail.text = "Choose another entry to see its terms."
            _more.hide()
            _breakdown.hide()
        _state_changed.call()


func quote_key(event: InputEvent) -> void:
    if _rows.is_empty() or not event is InputEventKey or not event.pressed or event.echo:
        return
    if event.keycode in [KEY_HOME, KEY_END]:
        var at := 0 if event.keycode == KEY_HOME else _rows.size() - 1
        _quotes.select(at)
        _quotes.ensure_current_is_visible()
        select_quote(at)
        _quotes.accept_event()


func filter_rows() -> void:
    var group := _goods.get_item_text(_goods.selected) if _goods.selected > 0 else ""
    _rows.clear()
    _quotes.clear()
    for row: Dictionary in _all_rows:
        if group.is_empty() or str(row.get("group", "")) == group:
            _rows.append(row)
            var icon: Texture2D = null
            if PAGES[_tab.selected] == "recruitment" and int(row.get("icon", -1)) >= 0:
                icon = _unit_icon.call(int(row.icon))
            _quotes.add_item(str(row.label), icon)
            _quotes.set_item_metadata(_quotes.item_count - 1, row)
            _quotes.set_item_tooltip(_quotes.item_count - 1, str(row.label))
    _quotes.visible = not _rows.is_empty()
    _hint.text = _status
    if _rows.is_empty():
        _detail.text = "No entries yet." if PAGES[_tab.selected] == "ledger" else "No current quotes."
        _commit.text = "Confirm"
        _commit.disabled = true
        _more.hide()
        _breakdown.hide()
    else:
        _quotes.select(0)
        select_quote(0)


func show_breakdown(on: bool) -> void:
    var page: String = PAGES[_tab.selected]
    var details := " payment schedule" if page == "credit" else " price and route"
    if page == "recruitment":
        details = " price breakdown"
    _more.text = ("Hide" if on else "Show") + details
    _breakdown.visible = on and _more.visible


func selected_city() -> int:
    return _destination.get_selected_id() - 1


func select_quote(index: int) -> void:
    var quote: Dictionary = _rows[index]
    _detail.text = str(quote.details)
    _breakdown.text = str(quote.get("breakdown", ""))
    _more.visible = not _breakdown.text.is_empty()
    show_breakdown(_more.button_pressed)
    var action := str(quote.get("action", ""))
    _commit.disabled = action.is_empty() or (not _editable and not quote.has("desk"))
    _commit.text = action if not action.is_empty() else "Confirm"


func confirm_trade() -> void:
    var selected := _quotes.get_selected_items()
    if _commit.disabled or selected.is_empty():
        return
    var quote: Dictionary = _rows[selected[0]]
    if quote.has("desk"):
        _switch_desk.call(str(quote.desk), int(quote.city), int(quote.get("venue", _venue)))
        return
    var token := str(quote.id)
    if not token.is_empty():
        load_quotes(selected_city(), token)
