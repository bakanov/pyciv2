extends VBoxContainer
## Human market UI. The host owns the wallet, inventories, selection tokens and pricing.

const ART = preload("res://native/harbor_market_art.gd")
const AUX := ["shop", "credit", "ledger", "markets", "orders", "advice", "warehouse"]
const BUY := false
const SELL := true
const CREAM := Color("#f9eacf")
const GOLD := Color("#e8bf76")
const MUTED := Color("#d0bfa5")
const INK := Color("#342a21")

var _menu: CenterContainer
var _art: RefCounted
var _query: Callable
var _changed: Callable
var _aux: Callable
var _venue_picker: OptionButton
var _city_picker: OptionButton
var _desk: OptionButton
var _category: OptionButton
var _place: Label
var _balance: Label
var _holds: Label
var _mast: TextureRect
var _sell: ItemList
var _buy: ItemList
var _sell_hint: Label
var _buy_hint: Label
var _sell_empty: Label
var _buy_empty: Label
var _sale_rows: Array = []
var _buy_rows: Array = []
var _side_header: Label
var _details: Label
var _terms: Button
var _more: Label
var _notice: Label
var _commit: Button
var _filters: HBoxContainer
var _board: HBoxContainer
var _banners: Array[Label] = []
var _venue := -1
var _city := -1
var _editable := false
var _chosen: Dictionary = {}
var _selling := true
var _account := 0
var _available := 0
var _small := false
var _loading := false
var _serif: SystemFont


func title_line(value: String, height: int, color: Color, serif := false) -> Label:
    var node := Label.new()
    node.text = value
    node.add_theme_font_size_override("font_size", height)
    node.add_theme_color_override("font_color", color)
    if serif:
        node.add_theme_font_override("font", _serif)
    node.clip_text = true
    node.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    return node


func picker(parent: Control, tag: String, tip: String) -> OptionButton:
    var node := OptionButton.new()
    node.name = tag
    node.tooltip_text = tip
    node.fit_to_longest_item = false
    node.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    node.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    node.custom_minimum_size = Vector2(70, 32)
    _menu.style_button(node)
    parent.add_child(node)
    return node


func build(menu: CenterContainer, interface: Control, query: Callable, changed: Callable,
        switch_desk: Callable, city_id := -1, venue_id := -1, food_first := false, quote := "") -> void:
    name = "HarborMarketplace"
    _menu = menu
    _art = ART.new(interface)
    _query = query
    _changed = changed
    _aux = switch_desk
    _city = city_id
    _venue = venue_id
    _serif = SystemFont.new()
    _serif.font_names = PackedStringArray(["DejaVu Serif", "Georgia", "Liberation Serif", "serif"])
    add_theme_constant_override("separation", 6)
    # The Board has its own title, and remains inside the shared, focus-following modal.
    _menu.header.hide()
    _menu.header.get_parent().add_theme_constant_override("separation", 7)
    var margin := _menu.header.get_parent().get_parent() as MarginContainer
    for side in ["top", "bottom", "left", "right"]:
        margin.add_theme_constant_override("margin_" + side, 9)
    var frame_style: StyleBoxFlat = ART.box("#46372d", "#b18f58", 2, 5)
    frame_style.set_border_width_all(3)
    frame_style.shadow_color = Color("#18110bc9")
    frame_style.shadow_size = 8
    _menu.find_child("Frame", true, false).add_theme_stylebox_override("panel", frame_style)

    var banner := PanelContainer.new()
    var cloth: StyleBoxFlat = ART.box("#572926", "#b69866", 7, 3)
    cloth.set_content_margin(SIDE_LEFT, 12)
    cloth.set_content_margin(SIDE_RIGHT, 14)
    banner.add_theme_stylebox_override("panel", cloth)
    add_child(banner)
    var header := HBoxContainer.new()
    header.add_theme_constant_override("separation", 10)
    banner.add_child(header)
    _mast = TextureRect.new()
    _mast.texture = ART.scale_seal()
    _mast.custom_minimum_size = Vector2(56, 49)
    _mast.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
    _mast.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
    header.add_child(_mast)
    var location := VBoxContainer.new()
    location.add_theme_constant_override("separation", 0)
    location.alignment = BoxContainer.ALIGNMENT_CENTER
    location.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    location.size_flags_stretch_ratio = 1.65
    header.add_child(location)
    location.add_child(title_line("H A R B O R   E X C H A N G E", 11, GOLD))
    _place = title_line("Marketplace", 25, CREAM, true)
    _place.name = "MarketName"
    location.add_child(_place)
    var purse := VBoxContainer.new()
    purse.add_theme_constant_override("separation", 0)
    purse.alignment = BoxContainer.ALIGNMENT_CENTER
    purse.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    header.add_child(purse)
    _holds = title_line("LOCAL MARKET BALANCE", 11, GOLD)
    _holds.name = "MarketAvailable"
    _holds.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
    purse.add_child(_holds)
    _balance = title_line("0 gold", 24, CREAM, true)
    _balance.name = "MarketBalance"
    _balance.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
    purse.add_child(_balance)

    _filters = HBoxContainer.new()
    _filters.add_theme_constant_override("separation", 6)
    add_child(_filters)
    _venue_picker = picker(_filters, "ShopVenue", "Choose a marketplace. Each market keeps its own gold balance.")
    _venue_picker.size_flags_stretch_ratio = 1.35
    _city_picker = picker(_filters, "ShopDestination", "Choose the receiving city for purchases")
    _city_picker.size_flags_stretch_ratio = 1.2
    _category = picker(_filters, "ShopCategory", "Filter both trays by cargo")
    for group in ["All cargo", "Resources", "Food"]:
        _category.add_item(group)
    _category.select(2 if food_first else 0)
    _category.item_selected.connect(func(_i: int): populate_trays())
    _desk = picker(_filters, "ShopDesk", "Switch desks to post standing orders, check trade advice or review accounts")
    for desk in ["Marketplace", "Credit", "Ledger", "My markets", "Market orders", "Trade advisor", "Warehouse"]:
        _desk.add_item(desk)
    _desk.item_selected.connect(func(index: int):
        if index > 0: _aux.call(AUX[index], _city, _venue))
    _venue_picker.item_selected.connect(func(_i: int):
        _venue = _venue_picker.get_selected_id() - 1
        refresh_market())
    _city_picker.item_selected.connect(func(_i: int):
        _city = _city_picker.get_selected_id() - 1
        refresh_market())

    _board = HBoxContainer.new()
    _board.add_theme_constant_override("separation", 8)
    add_child(_board)
    add_tray(SELL)
    add_tray(BUY)

    var order_frame := PanelContainer.new()
    var sheet: StyleBoxFlat = ART.box("#f7ecd5", "#b19872", 8, 3)
    sheet.border_width_left = 4
    order_frame.add_theme_stylebox_override("panel", sheet)
    add_child(order_frame)
    var ticket := VBoxContainer.new()
    ticket.add_theme_constant_override("separation", 2)
    order_frame.add_child(ticket)
    var terms_line := HBoxContainer.new()
    ticket.add_child(terms_line)
    _side_header = title_line("Choose a good", 17, INK, true)
    _side_header.name = "ShopOrder"
    _side_header.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    terms_line.add_child(_side_header)
    _terms = Button.new()
    _terms.name = "ShopTerms"
    _terms.text = "Full terms"
    _terms.toggle_mode = true
    _terms.tooltip_text = "Show the complete price, route and conditions"
    _menu.style_button(_terms)
    terms_line.add_child(_terms)
    _terms.toggled.connect(show_terms)
    _details = _menu.label("", 14)
    _details.name = "ShopDetails"
    _details.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    ticket.add_child(_details)
    _more = _menu.label("", 13)
    _more.name = "ShopBreakdown"
    ticket.add_child(_more)
    _more.hide()
    _notice = _menu.label("", 14)
    _notice.name = "ShopNotice"
    _notice.add_theme_color_override("font_color", Color("#f0d7a4"))
    add_child(_notice)
    _notice.hide()
    _commit = _menu.action(_menu.footer, "Select an offer", confirm_offer)
    _commit.name = "ShopConfirm"
    for state in ["normal", "hover", "pressed"]:
        _commit.add_theme_stylebox_override(state, ART.box("#365c50" if state == "normal" else "#426f60", "#90734b", 6, 3))
    for state in ["font_color", "font_hover_color", "font_pressed_color"]:
        _commit.add_theme_color_override(state, CREAM)
    _commit.disabled = true
    _menu.resized.connect(resize_board)
    resize_board()
    refresh_market()
    if quote.is_empty():
        _venue_picker.grab_focus.call_deferred()
    else:
        open_recommended_offer.call_deferred(quote)


func open_recommended_offer(quote: String) -> void:
    for i in _buy.item_count:
        if str(_buy.get_item_metadata(i).get("id", "")) == quote:
            select_offer(false, i)
            _buy.ensure_current_is_visible()
            _buy.grab_focus()
            return
    show_notice("The recommended quote changed. Choose a current offer.", true)


func add_tray(selling: bool) -> void:
    var frame := PanelContainer.new()
    frame.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    frame.size_flags_stretch_ratio = 0.79 if selling else 1.21
    var style: StyleBoxFlat = ART.box("#342c25", "#99794e", 4, 3)
    frame.add_theme_stylebox_override("panel", style)
    _board.add_child(frame)
    var col := VBoxContainer.new()
    col.add_theme_constant_override("separation", 3)
    frame.add_child(col)
    var band := PanelContainer.new()
    var band_style: StyleBoxFlat = ART.box("#523e2f" if selling else "#294844",
        "#786547" if selling else "#60766a", 5, 2)
    band_style.set_content_margin(SIDE_LEFT, 9)
    band.add_theme_stylebox_override("panel", band_style)
    col.add_child(band)
    var top := VBoxContainer.new()
    top.add_theme_constant_override("separation", 0)
    band.add_child(top)
    var heading := title_line("Your inventory" if selling else "Market catalogue", 21, CREAM, true)
    top.add_child(heading)
    _banners.append(heading)
    var hint := title_line("", 12, GOLD)
    top.add_child(hint)
    var list := ItemList.new()
    list.name = "SaleInventory" if selling else "MarketCatalogue"
    list.icon_mode = ItemList.ICON_MODE_LEFT if selling else ItemList.ICON_MODE_TOP
    list.max_columns = 1 if selling else 0
    list.same_column_width = true
    list.max_text_lines = 3
    list.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    list.auto_height = false
    list.add_theme_font_size_override("font_size", 13)
    list.add_theme_constant_override("h_separation", 4)
    list.add_theme_constant_override("v_separation", 5)
    list.add_theme_constant_override("icon_margin", 1)
    list.add_theme_constant_override("line_separation", 0)
    list.add_theme_color_override("font_color", CREAM)
    list.add_theme_color_override("font_hovered_color", Color.WHITE)
    list.add_theme_color_override("font_selected_color", Color("#fff9e3"))
    list.add_theme_stylebox_override("panel", ART.box("#3a3027" if selling else "#252a26", "#66533a", 4, 1))
    var highlight: StyleBoxFlat = ART.box("#65503a" if selling else "#405b50", "#f0c77d", 3, 2)
    highlight.set_border_width_all(2)
    list.add_theme_stylebox_override("selected", highlight)
    list.add_theme_stylebox_override("selected_focus", highlight)
    list.add_theme_stylebox_override("hovered_selected", highlight)
    list.add_theme_stylebox_override("hovered_selected_focus", highlight)
    list.add_theme_stylebox_override("hovered", ART.box("#443b30", "#8d7754", 3, 2))
    col.add_child(list)
    var empty: Label = _menu.label("", 13)
    empty.add_theme_color_override("font_color", MUTED)
    col.add_child(empty)
    list.item_selected.connect(func(index: int): select_offer(selling, index))
    list.gui_input.connect(func(event: InputEvent): list_key(list, selling, event))
    if selling:
        _sell = list
        _sell_hint = hint
        _sell_empty = empty
    else:
        _buy = list
        _buy_hint = hint
        _buy_empty = empty


func resize_board() -> void:
    if not is_instance_valid(_sell):
        return
    _small = _menu.size.y < 575 or _menu.size.x < 735
    _mast.custom_minimum_size = Vector2(36, 34) if _small else Vector2(59, 49)
    _place.add_theme_font_size_override("font_size", 20 if _small else 25)
    _balance.add_theme_font_size_override("font_size", 20 if _small else 24)
    for heading in _banners:
        heading.add_theme_font_size_override("font_size", 17 if _small else 21)
    for list in [_sell, _buy]:
        # Fixed minimum width stays zero so both sides are visible in a 640-pixel window.
        list.custom_minimum_size = Vector2(0, 109 if _small else clampf(_menu.size.y * 0.32, 180, 277))
        if list == _sell:
            # Compact ledger on the left, multi-column shop shelves on the right.
            list.fixed_column_width = 0
            list.fixed_icon_size = Vector2i(40, 31) if _small else Vector2i(56, 43)
        else:
            list.fixed_column_width = 92 if _small else 109
            list.fixed_icon_size = Vector2i(44, 34) if _small else Vector2i(70, 53)
        list.add_theme_font_size_override("font_size", 12 if _small else 13)
    _details.max_lines_visible = -1 if _terms.button_pressed else (2 if _small else 3)
    _board.add_theme_constant_override("separation", 4 if _small else 8)
    if not _chosen.is_empty():
        var chosen_list := _sell if _selling else _buy
        chosen_list.ensure_current_is_visible.call_deferred()


func refresh_market(token := "") -> void:
    if _loading: return
    _loading = true
    var response: Variant = JSON.parse_string(_query.call(JSON.stringify({
        "page":"shop", "venue":_venue, "city":_city, "accept":token})))
    _loading = false
    if not response is Dictionary or response.has("error") or not response.get("enabled", true):
        var msg := str(response.get("error", "The marketplace is unavailable.")) if response is Dictionary else "The marketplace is unavailable."
        if not token.is_empty():
            refresh_market()
        else:
            _sale_rows.clear()
            _buy_rows.clear()
            populate_trays()
        show_notice(msg, true)
        return
    _editable = bool(response.get("editable", false))
    _venue = int(response.get("venue", -1))
    _city = int(response.get("city", -1))
    _account = int(response.get("balance", 0))
    _available = int(response.get("available", _account))
    _place.text = str(response.get("venue_name", "No connected market"))
    if _place.text.is_empty(): _place.text = "No connected market"
    _place.tooltip_text = _place.text
    _balance.text = "%d gold" % _account
    var held := int(response.get("held", 0))
    if _account > 0 and bool(response.get("first_sale_required", false)):
        _holds.text = "FIRST SALE UNLOCKS FUNDS"
        _balance.tooltip_text = "Sell goods here once to spend the gold already earned at this market."
    elif held > 0:
        _holds.text = "%d AVAILABLE  ·  %d HELD" % [_available, held]
        _balance.tooltip_text = "%d gold is available. Open bids and food orders reserve %d gold here." % [_available, held]
    else:
        _holds.text = "LOCAL MARKET BALANCE"
        _balance.tooltip_text = "%d gold is available at this market." % _available
    _venue_picker.clear()
    for entry: Dictionary in response.get("venues", []):
        _venue_picker.add_item("Market · " + str(entry.name), int(entry.id) + 1)
        _venue_picker.get_popup().set_item_tooltip(_venue_picker.item_count - 1, str(entry.get("detail", "")))
        if int(entry.id) == _venue: _venue_picker.select(_venue_picker.item_count - 1)
    if _venue_picker.item_count == 0: _venue_picker.add_item("No reachable markets", 0)
    _venue_picker.disabled = _venue < 0
    _city_picker.clear()
    for entry: Dictionary in response.get("sites", []):
        _city_picker.add_item("Deliver to · " + str(entry.name), int(entry.id) + 1)
        if int(entry.id) == _city: _city_picker.select(_city_picker.item_count - 1)
    if _city_picker.item_count == 0: _city_picker.add_item("No receiving city", 0)
    _city_picker.disabled = _city < 0
    _sale_rows = response.get("sell_rows", [])
    _buy_rows = response.get("buy_rows", [])
    _sell_empty.text = str(response.get("sell_hint", "No sale offers here. Connect a surplus deposit or a city with spare food."))
    _buy_empty.text = str(response.get("buy_hint", "No reachable cargo for this city. Try another destination or market."))
    populate_trays()
    show_notice(str(response.get("notice", "")), false)
    if not token.is_empty() and not _notice.text.is_empty(): _changed.call()


func show_notice(message: String, error: bool) -> void:
    _notice.text = message
    _notice.visible = not message.is_empty()
    _notice.add_theme_color_override("font_color", Color("#ffd5be") if error else Color("#f2dbac"))


func fill_tray(list: ItemList, rows: Array, selling: bool) -> void:
    list.clear()
    var n := 0
    for r: Dictionary in rows:
        var food := str(r.get("good", "")).to_lower() == "food" or str(r.get("kind", "")) == "food"
        if (_category.selected == 1 and food) or (_category.selected == 2 and not food): continue
        var good := str(r.get("good", r.get("label", "Goods")))
        var quantity := int(r.get("quantity", 1))
        var first := "%d %s" % [quantity, good] if quantity > 1 else good
        var amount := int(r.get("price", 0))
        var peer := str(r.get("counterparty", r.get("supplier", "")))
        if selling:
            peer = str(r.get("counterparty", r.get("destination", "")))
            if str(r.get("kind", "")) == "resale": peer = "Brokered resale"
            if str(r.get("kind", "")) == "vendor_sale": peer = "Harbor merchants"
        elif r.get("abstract", false):
            peer = "Harbor merchants"
        var card := first + "\n" + ("+%d gold" % amount if selling else "%d gold" % amount)
        if selling:
            card = "%s  ·  +%d gold" % [first, amount]
            if str(r.get("kind", "")) == "resale": card = "Broker " + card
        elif not peer.is_empty():
            card += "\n" + ("Merchants" if r.get("abstract", false) else peer)
        list.add_item(card, _art.tile(r))
        list.set_item_metadata(n, r)
        list.set_item_tooltip(n, str(r.get("label", first)) + "\n" + str(r.get("reason", "") if not r.get("enabled", false) else r.get("detail", "")))
        if not r.get("enabled", false):
            # Keep inspected/keyboard selection possible so the reason is always available.
            list.set_item_custom_fg_color(n, Color("#d0c4ae"))
            list.set_item_icon_modulate(n, Color("#d5c7b7"))
        n += 1
    if selling:
        _sell_hint.text = "SELL  ·  EARN GOLD HERE"
        _sell_empty.visible = n == 0
        if n == 0 and not rows.is_empty(): _sell_empty.text = "No sale offers match this cargo filter."
    else:
        _buy_hint.text = "BUY  ·  SPEND LOCAL GOLD"
        _buy_empty.visible = n == 0
        if n == 0 and not rows.is_empty(): _buy_empty.text = "No purchases match this cargo filter."


func populate_trays() -> void:
    fill_tray(_sell, _sale_rows, true)
    fill_tray(_buy, _buy_rows, false)
    _chosen = {}
    _terms.set_pressed_no_signal(false)
    _terms.hide()
    _more.hide()
    _side_header.text = "Choose a good"
    _details.text = ("Sell from your inventory to earn gold here. Select a market offer on the right to spend it."
        if _venue >= 0 else "A reachable Marketplace is required. Connect a city by road or harbor and establish peaceful contacts.")
    if not _editable:
        _details.text += " Viewing only until your turn."
    _commit.disabled = true
    _commit.text = "Select an offer"


func list_key(list: ItemList, selling: bool, event: InputEvent) -> void:
    if list.item_count == 0 or not event is InputEventKey or not event.pressed or event.echo: return
    if event.keycode in [KEY_HOME, KEY_END]:
        select_offer(selling, 0 if event.keycode == KEY_HOME else list.item_count - 1)
        list.ensure_current_is_visible()
        list.accept_event()


func select_offer(selling: bool, index: int) -> void:
    var from := _sell if selling else _buy
    var other := _buy if selling else _sell
    if index < 0 or index >= from.item_count: return
    other.deselect_all()
    from.select(index)
    _chosen = from.get_item_metadata(index)
    _selling = selling
    var price := int(_chosen.get("price", 0))
    var good := str(_chosen.get("good", "Goods"))
    var quantity := int(_chosen.get("quantity", 1))
    var cargo := ("%d %s" % [quantity, good]) if quantity > 1 else good
    var broker := str(_chosen.get("kind", "")) == "resale"
    var heading := "BROKER" if broker else "SELL" if selling else "BUY"
    _side_header.text = "%s   ·   %s   ·   %s%d gold" % [heading, cargo, "+" if selling else "−", price]
    var counterparty := str(_chosen.get("counterparty", _chosen.get("supplier", "")))
    if not counterparty.is_empty(): _side_header.text += "   ·   " + counterparty
    _side_header.tooltip_text = str(_chosen.get("label", ""))
    var reason := str(_chosen.get("reason", ""))
    var terms := str(_chosen.get("detail", _chosen.get("details", "")))
    _details.text = (reason + ("\n" if not terms.is_empty() else "") if not reason.is_empty() else "") + terms
    _more.text = str(_chosen.get("breakdown", ""))
    _terms.show()
    show_terms(_terms.button_pressed)
    _commit.text = str(_chosen.get("button", "Confirm sale" if selling else "Confirm purchase"))
    _commit.disabled = not _editable or not bool(_chosen.get("enabled", false)) or str(_chosen.get("action", "")).is_empty()
    _commit.tooltip_text = reason if _commit.disabled else str(_chosen.get("label", ""))
    show_notice("", false)


func show_terms(on: bool) -> void:
    _terms.text = "Fewer details" if on else "Full terms"
    _details.max_lines_visible = -1 if on else (2 if _small else 3)
    _more.visible = on and not _more.text.is_empty()


func confirm_offer() -> void:
    if _loading or _chosen.is_empty() or _commit.disabled: return
    var token := str(_chosen.get("action", ""))
    if token.is_empty(): return
    _commit.disabled = true
    refresh_market(token)
