extends SceneTree
# Exercise both trays, message states and responsive geometry independently of campaign data.

const MENU = preload("res://native/menu_frame.gd")
const ART = preload("res://native/harbor_market_art.gd")
const SHOP = preload("res://native/harbor_marketplace.gd")
var wallet := 0
var accepted := 0
var held := 0
var passive_fees := 0


func _initialize() -> void: run.call_deferred()


func check(test: bool, message: String) -> bool:
    if not test:
        push_error(message)
        quit(1)
    return test


func expect_glyph(glyph: Image, shapes: Dictionary, good: String) -> bool:
    if not check(not glyph.is_empty() and glyph.get_used_rect().has_area(), "Missing standalone illustration for " + good): return false
    var checksum := hash(glyph.get_data())
    if not check(not shapes.has(checksum), "Standalone cargo illustrations should be distinct: " + good): return false
    shapes[checksum] = true
    return true


func response(encoded: String) -> String:
    var req: Dictionary = JSON.parse_string(encoded)
    var venue := int(req.venue)
    if venue < 0: venue = 3
    var message := ""
    if req.accept == "sell1" and venue == 3:
        wallet += 23
        accepted += 1
        message = "Sale cleared at Ostia."
    if req.accept == "buy1" and wallet >= 19 and venue == 3:
        wallet -= 19
        accepted += 1
        message = "Iron lease signed."
    var credit := wallet if venue == 3 else 0
    var right: Array = []
    for i in 16:
        right.append({"good":"Iron" if i % 2 == 0 else "Food", "quantity":1 + i % 4, "price":19,
                "supplier":"China", "detail":"Delivered to Ostia. Paid from this marketplace.",
                "kind":"purchase" if i % 2 == 0 else "food", "action":"buy1",
                "button":"Buy iron", "label":"Offer", "enabled":credit >= 19,
                "reason":"" if credit >= 19 else "Earn 19 more gold at this market.",
                "breakdown":"Freight 2 gold. Market fee 1 gold."})
    var left: Array = []
    for i in 9:
        left.append({"good":"Wines" if i % 2 == 0 else "Food", "quantity":1, "price":23,
                "destination":"China", "detail":"Sell surplus from your road network.",
                "kind":"vendor_sale", "action":"sell1", "button":"Sell wines", "label":"Wine sale", "enabled":true})
    return JSON.stringify({"venue":venue, "city":7, "editable":true, "enabled":true,
        "venue_name":"Ostia" if venue == 3 else "Luoyang", "balance":credit + (passive_fees if venue == 4 else 0), "available":maxi(0, credit - held),
        "held":held if venue == 3 else 0, "first_sale_required":venue == 4 or accepted == 0,
        "venues":[{"id":3,"name":"Ostia"},{"id":4,"name":"Luoyang"}], "sites":[{"id":7,"name":"Ostia"}],
        "sell_rows":left, "buy_rows":right, "notice":message})


func frames(n := 3) -> void:
    for _i in n: await process_frame


func click_at(point: Vector2) -> void:
    var move := InputEventMouseMotion.new()
    move.position = point
    root.push_input(move, true)
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = point
        event.button_index = MOUSE_BUTTON_LEFT
        event.pressed = pressed
        root.push_input(event, true)
    await frames()


func run() -> void:
    root.size = Vector2i(1050, 720)
    var shapes := {}
    for good in ["Iron","Horses","Wines","Furs","Food","Dyes","Silks","Incense","Ivory","Gems","Spices",
            "Aluminum","Rubber","Oil","Coal","Saltpeter","Uranium"]:
        var glyph: Image = ART.symbol(good)
        if not expect_glyph(glyph, shapes, good): return
    var menu := MENU.new()
    root.add_child(menu)
    menu.build("Exchange", 956)
    var shop := SHOP.new()
    menu.body.add_child(shop)
    shop.build(menu, null, response, func(): pass, func(_desk, _city, _venue): pass)
    menu.action(menu.footer, "Back to map", func(): pass)
    await frames(6)
    var left := shop.find_child("SaleInventory", true, false) as ItemList
    var right := shop.find_child("MarketCatalogue", true, false) as ItemList
    var commit := menu.find_child("ShopConfirm", true, false) as Button
    var balance := shop.find_child("MarketBalance", true, false) as Label
    var details := shop.find_child("ShopDetails", true, false) as Label
    if not check(left.item_count == 9 and right.item_count == 16 and commit.disabled, "Unexpected shop opening state"): return
    await click_at(right.global_position + right.get_item_rect(0).get_center())
    if not check(commit.disabled and "Earn 19" in details.text, "Unaffordable item could not be inspected"): return
    await click_at(left.global_position + left.get_item_rect(0).get_center())
    if not check(not commit.disabled and right.get_selected_items().is_empty(), "Only one tray can select a good"): return
    await click_at(commit.get_global_rect().get_center())
    if not check(balance.text == "23 gold" and commit.disabled and accepted == 1, "Sale did not refresh local credit"): return
    await click_at(right.global_position + right.get_item_rect(0).get_center())
    await click_at(commit.get_global_rect().get_center())
    if not check(balance.text == "4 gold" and commit.disabled and accepted == 2, "Purchase did not debit the market purse"): return
    var state := shop.find_child("MarketAvailable", true, false) as Label
    held = 3
    shop.refresh_market()
    if not check(state.text == "1 AVAILABLE  ·  3 HELD", "Food hold missing from wallet"): return
    var venues := shop.find_child("ShopVenue", true, false) as OptionButton
    venues.select(1)
    venues.item_selected.emit(1)
    if not check(balance.text == "0 gold", "New venue showed previous balance"): return
    passive_fees = 8
    shop.refresh_market()
    if not check(balance.text == "8 gold" and state.text == "FIRST SALE UNLOCKS FUNDS"
            and "HELD" not in state.text, "Passive fees confused with a food order"): return
    root.size = Vector2i(640, 480)
    await frames(6)
    var viewport := root.get_visible_rect()
    if not check(viewport.encloses(left.get_global_rect()) and viewport.encloses(right.get_global_rect())
            and viewport.encloses(commit.get_global_rect()) and left.get_global_rect().end.x <= right.global_position.x,
            "The two inventories or settlement control do not fit at 640×480"): return
    if not check(left.get_v_scroll_bar().visible and right.get_v_scroll_bar().visible, "Both inventories should scroll independently"): return
    await click_at(right.global_position + right.get_item_rect(0).get_center())
    var shot := OS.get_environment("OPENCIV3_TEST_SHOP_LAYOUT_PNG")
    if not shot.is_empty() and DisplayServer.get_name() != "headless":
        await RenderingServer.frame_post_draw
        root.get_texture().get_image().save_png(shot)
    if not check(commit.disabled and "Earn 19" in details.text,
            "Compact mode lost selection. Hover %s; item rect %s; list %s; details %s" % [root.gui_get_hovered_control(), right.get_item_rect(0), right.get_global_rect(), details.text]): return
    print("Shop layout verified · both trays, unavailable quotes, wallet isolation, sale, purchase and 640×480 scrolling")
    quit()
