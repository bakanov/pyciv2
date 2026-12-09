extends VBoxContainer
## Standing orders and trade dispatches both read authoritative terms from the human player's session.

const ART = preload("res://native/harbor_market_art.gd")
const INK := Color("#392919")
const LIGHT := Color("#f7ecd5")
const GOLD := Color("#e8bf76")

var _menu: CenterContainer
var _query: Callable
var _changed: Callable
var _navigate: Callable
var _acknowledge: Callable
var _page := ""
var _city := -1
var _venue := -1
var _view: Dictionary = {}
var _choices: Array = []
var _choice: Dictionary = {}
var _selection: Dictionary = {}
var _venue_picker: OptionButton
var _side: OptionButton
var _cities: OptionButton
var _goods: OptionButton
var _price: SpinBox
var _price_label: Label
var _submit: Button
var _account: Label
var _hosting: Label
var _guide: Label
var _form: VBoxContainer
var _list: ItemList
var _detail: Label
var _message: Label
var _row_action: Button
var _market: Button


func line(parent: Container, value: String, tag: String, font_size := 14) -> Label:
    var node: Label = _menu.label(value, font_size)
    node.name = tag
    parent.add_child(node)
    return node


func combo(parent: Container, tag: String, tip: String) -> OptionButton:
    var node := OptionButton.new()
    node.name = tag
    node.tooltip_text = tip
    node.fit_to_longest_item = false
    node.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    node.custom_minimum_size = Vector2(70, 32)
    node.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    _menu.style_button(node)
    parent.add_child(node)
    return node


func build(menu: CenterContainer, query: Callable, changed: Callable, navigate: Callable, city: int, venue: int, page: String, acknowledge: Callable) -> void:
    name = "MarketOrders" if page == "orders" else "TradeAdvice"
    _menu = menu
    _query = query
    _changed = changed
    _navigate = navigate
    _acknowledge = acknowledge
    _page = page
    _city = city
    _venue = venue
    add_theme_constant_override("separation", 6)
    var plaque := PanelContainer.new()
    plaque.add_theme_stylebox_override("panel", ART.box("#294844", "#9d845a", 9, 3))
    add_child(plaque)
    var band := VBoxContainer.new()
    plaque.add_child(band)
    _account = line(band, "", "OrderMasthead", 18)
    _account.add_theme_color_override("font_color", LIGHT)
    _guide = line(band, "", "OrderGuide", 14)
    _guide.add_theme_color_override("font_color", GOLD)

    if page == "orders":
        var places := HBoxContainer.new()
        add_child(places)
        _venue_picker = combo(places, "OrderVenue", "Choose which market's standing orders to see")
        var advisor := _menu.action(places, "Trade advisor", func(): _navigate.call("advice", _city, _venue)) as Button
        advisor.size_flags_horizontal = Control.SIZE_SHRINK_END
        advisor.custom_minimum_size.x = 116
        _venue_picker.item_selected.connect(func(_i: int):
            _venue = _venue_picker.get_selected_id() - 1
            _choice = {}
            fetch())
        _hosting = line(self, "", "OrderHosting", 14)
        _form = VBoxContainer.new()
        add_child(_form)
        _form.add_theme_constant_override("separation", 4)
        var terms := HBoxContainer.new()
        _form.add_child(terms)
        _side = combo(terms, "OrderSide", "Choose a bid to buy or an offer to sell")
        _side.add_item("Buy · bid")
        _side.add_item("Sell · offer")
        _cities = combo(terms, "OrderCity", "Choose a delivery city or the source of a sale")
        _cities.size_flags_stretch_ratio = 1.2
        _goods = combo(terms, "OrderGood", "Choose a resource or food lot")
        _goods.size_flags_stretch_ratio = 1.2
        var enter := HBoxContainer.new()
        _form.add_child(enter)
        _price_label = line(enter, "Maximum bid", "OrderPriceLabel")
        _price_label.autowrap_mode = TextServer.AUTOWRAP_OFF
        _price = SpinBox.new()
        _price.name = "OrderLimit"
        _price.min_value = 1
        _price.max_value = 9999
        _price.step = 1
        _price.rounded = true
        _price.suffix = "gold"
        _price.custom_minimum_size.x = 94
        enter.add_child(_price)
        _submit = _menu.action(enter, "Post bid", post_order)
        _submit.name = "PostMarketOrder"
        _side.item_selected.connect(func(_i: int): populate_cities())
        _cities.item_selected.connect(func(_i: int):
            _city = _cities.get_selected_id() - 1
            populate_goods())
        _goods.item_selected.connect(func(_i: int): select_good())
    _list = ItemList.new()
    _list.name = "StandingListings" if page == "orders" else "TradeDispatches"
    _list.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    _list.custom_minimum_size.y = 95 if page == "orders" else 156
    _list.add_theme_font_size_override("font_size", 15)
    _list.add_theme_stylebox_override("panel", ART.box("#fbf3de","#a18d6a",5,2))
    _list.add_theme_color_override("font_color", INK)
    _list.add_theme_color_override("font_selected_color", LIGHT)
    _list.add_theme_stylebox_override("selected", ART.box("#385c58","#ad965d",4,2))
    _list.add_theme_stylebox_override("selected_focus", ART.box("#385c58","#ad965d",4,2))
    _list.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    add_child(_list)
    _list.item_selected.connect(select_row)
    _detail = line(self, "", "StandingDetails")
    _message = line(self, "", "OrderNotice")
    _message.add_theme_color_override("font_color", Color("#234f42"))
    if page == "orders": move_child(_message, 2)
    _row_action = _menu.action(_menu.footer, "Cancel listing" if page == "orders" else "Open market", row_action)
    _row_action.name = "StandingAction"
    _market = _menu.action(_menu.footer, "Back to market", func(): _navigate.call("shop", _city, _venue))
    _market.name = "BackToMarket"
    _menu.bind_cancel(_market)
    fetch({"mark_read":true} if page == "advice" else {})
    if page == "advice":
        _list.grab_focus.call_deferred()
    else:
        _venue_picker.grab_focus.call_deferred()


func fetch(extra := {}) -> void:
    var request := {"page":_page, "venue":_venue, "city":_city}
    request.merge(extra, true)
    var response: Variant = JSON.parse_string(_query.call(JSON.stringify(request)))
    var error := str(response.get("error", "")) if response is Dictionary else "The market desk is unavailable."
    if not error.is_empty():
        if not extra.is_empty() and _page == "orders":
            fetch()
        else:
            _row_action.disabled = true
            if _form != null: _form.hide()
            _list.clear()
            _detail.text = ""
        _message.text = error
        _message.show()
        return
    _view = response
    _selection = {}
    _message.text = str(response.get("notice", ""))
    _message.visible = not _message.text.is_empty()
    if _page == "orders":
        _venue = int(response.get("venue", -1))
        _venue_picker.clear()
        for v: Dictionary in response.get("venues", []):
            _venue_picker.add_item(str(v.name) + (" · your market" if v.get("owned", false) else ""), int(v.id) + 1)
            if int(v.id) == _venue: _venue_picker.select(_venue_picker.item_count - 1)
        if _venue_picker.item_count == 0: _venue_picker.add_item("No reachable markets", 0)
        _venue_picker.disabled = _venue < 0
        _account.text = "%s  ·  %d gold available" % [str(response.get("venue_name", "Order book")), int(response.get("available", 0))]
        _hosting.text = "This turn · %d local fees · %s treasury gold" % [
            int(response.get("hosting_collected", 0)), str(response.get("commission_collected", "0"))]
        _hosting.tooltip_text = "Open listings may earn %d local gold per turn. Active leases accrue %s treasury gold per turn. New foreign parties are charged %s per active turn." % [
            int(response.get("hosting_rate", 0)), str(response.get("commission_rate", "0")), str(response.get("new_commission", "0"))]
        _hosting.visible = _venue >= 0
        _choices = response.get("choices", [])
        _form.visible = bool(response.get("can_post", false))
        populate_cities()
    else:
        _account.text = "Trade dispatches"
        _guide.text = "Select a recommendation or dispatch to see its terms and visit the market."
    _list.clear()
    for row: Dictionary in response.get("rows", []):
        var caption := str(row.get("label", ""))
        if _page == "advice": caption = "Turn %d  ·  %s" % [int(row.get("turn", 0)), caption]
        var n := _list.add_item(caption)
        _list.set_item_metadata(n, row)
        _list.set_item_tooltip(n, str(row.get("message", caption)) + "\n" + str(row.get("detail", "")))
    _list.visible = _list.item_count > 0
    if _list.item_count > 0:
        _list.select(0)
        select_row(0)
    else:
        _detail.text = "No standing bids or offers here." if _page == "orders" else "No dispatches yet. New trade advice will appear here and on the map."
        _row_action.disabled = true
    if extra.get("order_action", "") == "cancel" and _list.item_count > 0:
        _list.deselect_all()
        _selection = {}
        _row_action.disabled = true
        _detail.text = "Select another listing to see its terms."
    if extra.get("mark_read", false):
        var latest := -1
        for row: Dictionary in response.get("rows", []):
            latest = maxi(latest, int(row.get("id", -1)))
        _acknowledge.call(latest)
    if extra.has("order_action") or extra.get("mark_read", false): _changed.call()


func selected_side() -> String:
    return "sell" if _side.selected == 1 else "buy"


func populate_cities() -> void:
    var side := selected_side()
    var ids: Array[int] = []
    _cities.clear()
    for c: Dictionary in _choices:
        if str(c.side) != side or int(c.city) in ids: continue
        ids.append(int(c.city))
        var caption := ("From · " if side == "sell" else "Deliver to · ") + str(c.get("city_name", "City"))
        _cities.add_item(caption, int(c.city) + 1)
        if int(c.city) == _city: _cities.select(_cities.item_count - 1)
    if ids.is_empty():
        _cities.add_item("No source cities" if side == "sell" else "No receiving cities", 0)
    _cities.disabled = ids.is_empty()
    if not ids.is_empty(): _city = _cities.get_selected_id() - 1
    populate_goods()


func populate_goods() -> void:
    _goods.clear()
    for c: Dictionary in _choices:
        if str(c.side) != selected_side() or int(c.city) != _city: continue
        var quantity := int(c.get("quantity", 1))
        var caption := "%d %s" % [quantity, str(c.good)] if quantity > 1 else str(c.good)
        var i := _goods.item_count
        _goods.add_item(caption)
        _goods.set_item_metadata(i, c)
        if c.get("resource") == _choice.get("resource") and quantity == int(_choice.get("quantity", 0)):
            _goods.select(i)
    if _goods.item_count == 0: _goods.add_item("No goods available")
    select_good()


func select_good() -> void:
    var selected: Variant = _goods.get_item_metadata(_goods.selected) if _goods.selected >= 0 else null
    _choice = selected if selected is Dictionary else {}
    var sell := selected_side() == "sell"
    _price_label.text = "Minimum ask" if sell else "Maximum bid"
    _price.tooltip_text = "Gross asking price before seller costs" if sell else "Maximum total with delivery and buyer commission"
    _submit.text = "Post offer" if sell else "Post bid"
    _submit.disabled = _choice.is_empty() or not bool(_view.get("editable", false))
    _price.editable = not _submit.disabled
    _price.min_value = maxi(1, int(_choice.get("minimum", 0))) if sell else 1
    if not _choice.is_empty(): _price.value = maxi(1, int(_choice.get("suggested_price", 1)))
    _goods.disabled = _choice.is_empty()
    var terms := str(_view.get("status", ""))
    var side_terms: Variant = _view.get("terms", {})
    if side_terms is Dictionary: terms = str(side_terms.get(selected_side(), terms))
    if _form.visible:
        var fee := int(_view.get("ask_fee" if sell else "bid_fee", 0))
        var fee_text := "%d gold/turn in listing fees" % fee if fee else "no listing fee at your own market"
        var limit_text := "gross ask (%d gold minimum)" % int(_price.min_value) if sell else "delivered price limit"
        terms = "Set %s for the whole lot · %s · %d turns to match." % [
            limit_text, fee_text, int(_view.get("duration", 5))]
        if bool(_view.get("owned", false)): terms += " Unmatched listings can move to a larger merchant market."
    if _choice.is_empty() and _form.visible:
        terms = ("No connected surplus to offer at this market. " if sell else "No eligible deliveries at this market. ") + terms
    _guide.text = terms


func post_order() -> void:
    if _submit.disabled or _choice.is_empty(): return
    _price.apply()
    fetch({"order_action":"place", "side":selected_side(), "city":int(_choice.city),
        "resource":int(_choice.resource), "quantity":int(_choice.quantity), "price":int(_price.value)})


func select_row(index: int) -> void:
    _selection = _list.get_item_metadata(index)
    var full := str(_selection.get("detail", ""))
    var message := str(_selection.get("message", _selection.get("label", "")))
    _detail.text = message + "\n" + full if _page == "advice" and not message in full else full
    if _page == "orders":
        var fillable := bool(_selection.get("fillable", false))
        _row_action.text = "Authorize resale" if fillable else "Cancel listing"
        _row_action.disabled = not (fillable or bool(_selection.get("cancellable", false)))
    else:
        _row_action.text = "Open recommended offer" if _selection.has("quote") else (
            "View order book" if str(_selection.get("page", "shop")) == "orders" else "Open market")
        _row_action.disabled = int(_selection.get("venue", -1)) < 0


func row_action() -> void:
    if _row_action.disabled or _selection.is_empty(): return
    if _page == "orders":
        var action := "fill" if bool(_selection.get("fillable", false)) else "cancel"
        fetch({"order_action":action, "order_id":_selection.id})
    else:
        _navigate.call(str(_selection.get("page", "shop")), int(_selection.get("city", -1)),
            int(_selection.get("venue", -1)), str(_selection.get("quote", "")))
