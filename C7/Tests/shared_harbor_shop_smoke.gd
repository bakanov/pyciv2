extends SceneTree
# Drive the actual shop in the rendered game. Every action is checked against the live advisor.

var shell: Node
var ui: Control
var panel: Control
var venues: OptionButton
var sell: ItemList
var buy: ItemList
var confirm: Button
var balance: Label
var terms: Label


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func frames(count := 3) -> void:
    for ignored in count:
        await process_frame


func click_at(pos: Vector2) -> void:
    var move := InputEventMouseMotion.new()
    move.position = pos
    root.push_input(move, true)
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.button_index = MOUSE_BUTTON_LEFT
        event.position = pos
        event.pressed = pressed
        root.push_input(event, true)
    await frames()


func find_offer(items: ItemList, side: String, positive := true) -> int:
    var chosen := -1
    for i in items.item_count:
        var row: Dictionary = items.get_item_metadata(i)
        if positive and not row.enabled:
            continue
        if side == "sell" and row.kind in ["vendor_sale", "sale"] and row.good != "Food":
            if chosen < 0 or int(row.price) > int(items.get_item_metadata(chosen).price):
                chosen = i
        if side == "buy" and row.kind == "purchase" and row.good == "Iron" and not row.abstract:
            return i
        if side == "food" and row.kind == "food" and int(row.quantity) == 3 and not row.abstract:
            return i
    return chosen


func view() -> Dictionary:
    return JSON.parse_string(shell.game.advisor_interface("harbor-exchange", JSON.stringify({
        "page":"shop", "venue":venues.get_selected_id()-1, "city":ui.find_child("ShopDestination",true,false).get_selected_id()-1})))


func set_venue(index: int) -> void:
    venues.select(index)
    venues.item_selected.emit(index)
    await frames()


func take(items: ItemList, index: int) -> void:
    # ItemList supports both mouse and keyboard, state and metadata are authoritative.
    items.select(index)
    items.item_selected.emit(index)
    await frames()
    await click_at(confirm.get_global_rect().get_center())


func visible_box(control: Control) -> bool:
    var rect := root.get_visible_rect()
    var parent := control.get_parent()
    while parent != null:
        if parent is Control and (parent.clip_contents or parent is ScrollContainer):
            rect = rect.intersection(parent.get_global_rect())
        parent = parent.get_parent()
    return control.is_visible_in_tree() and rect.grow(1).encloses(control.get_global_rect())

func click_offer(items: ItemList, index: int) -> bool:
    items.select(index)
    items.ensure_current_is_visible()
    items.deselect_all()
    await frames()
    for y in range(10, int(items.size.y)-6, 8):
        for x in range(10, int(items.size.x)-22, 8):
            var pos := Vector2(x,y)
            if items.get_item_at_position(pos,true) == index:
                await click_at(items.global_position + pos)
                return items.is_selected(index)
    return false

func key(code: Key) -> void:
    for pressed in [true,false]:
        var event := InputEventKey.new()
        event.keycode = code
        event.physical_keycode = code
        event.pressed = pressed
        root.push_input(event,true)
    await frames()

func screenshot(path: String) -> void:
    if not path.is_empty() and DisplayServer.get_name() != "headless":
        await frames()
        await RenderingServer.frame_post_draw
        var error := root.get_texture().get_image().save_png(path)
        check(error == OK, "Could not write shop screenshot: " + path)


func run() -> void:
    root.size = Vector2i(1050, 720)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    shell = current_scene
    var started: String = shell.open_campaign(OS.get_environment("OPENCIV3_MERCHANT_COAST"))
    if not check(started.is_empty(), started):
        return
    ui = shell.native_interface
    await frames()
    var toolbar := shell.find_child("OpenHarborExchange",true,false) as Button
    if not check(toolbar != null and toolbar.is_visible_in_tree(),"Exchange missing from live map"):
        return
    await click_at(toolbar.get_global_rect().get_center())
    panel = ui.find_child("HarborMarketplace",true,false)
    if not check(panel != null and panel.is_visible_in_tree(),"Toolbar did not open the venue shop"):
        return
    venues = panel.find_child("ShopVenue",true,false)
    sell = panel.find_child("SaleInventory",true,false)
    buy = panel.find_child("MarketCatalogue",true,false)
    confirm = ui.find_child("ShopConfirm",true,false)
    balance = panel.find_child("MarketBalance",true,false)
    terms = panel.find_child("ShopDetails",true,false)
    if not check(sell != null and buy != null and venues != null and venues.item_count >= 2,
            "Missing selected venue or distinct inventory and catalogue"):
        return
    var ostia_index := venues.get_item_index(1)  # city id 0, UI ids are offset by one
    if not check(ostia_index >= 0,"Cannot browse Ostia market"):
        return
    await set_venue(ostia_index)
    var opening := view()
    if not check(opening.balance == 0 and opening.treasury > 0 and buy.item_count >= 3 and sell.item_count > 0,
            "Invalid opening at Ostia: " + str(opening.get("error","wallet or offers missing"))):
        return
    var offered_goods := {}
    for i in buy.item_count: offered_goods[buy.get_item_metadata(i).good] = true
    if not check(offered_goods.size() >= 9 and buy.get_v_scroll_bar().visible,"Multi-resource catalog did not expose overflow"): return
    buy.grab_focus()
    await key(KEY_END)
    if not check(buy.get_selected_items().size() == 1 and buy.get_selected_items()[0] == buy.item_count - 1
            and buy.get_v_scroll_bar().value > 0 and confirm.disabled and not terms.text.is_empty(),
            "Last unpaid offer must be reachable and inspectable by keyboard"): return
    await key(KEY_HOME)
    var sale := find_offer(sell,"sell")
    if not check(sale >= 0,"No paid export at this venue"):
        return
    var income: int = sell.get_item_metadata(sale).price
    if not check(await click_offer(sell,sale) and not confirm.disabled,"Pointer could not select the sale"): return
    if not check(visible_box(balance) and visible_box(venues) and visible_box(sell) and visible_box(buy)
            and visible_box(confirm) and visible_box(terms),"Desktop scroll frame clips core shop controls"): return
    await screenshot(OS.get_environment("OPENCIV3_SHOP_SALE"))
    await take(sell,sale)
    var funded := view()
    if not check(confirm.disabled, "A second click after sale could confirm a different offer"): return
    if not check(int(funded.balance) == income and str(income) in balance.text and funded.treasury == opening.treasury,
            "Selling did not credit only the selected account: " + balance.text):
        return
    await set_venue((ostia_index+1) % venues.item_count)
    if not check(view().balance == 0 and "0" in balance.text,"Money has leaked to another venue"):
        return
    await set_venue(ostia_index)
    if not check(int(view().balance) == income,"Lost balance when switching back to Ostia"):
        return
    var iron := find_offer(buy,"buy")
    if not check(iron >= 0,"Sale did not unlock a peer iron quote"):
        return
    var cost: int = buy.get_item_metadata(iron).price
    if not check(await click_offer(buy,iron),"Pointer could not select the iron lease"): return
    await frames()
    if not check(not confirm.disabled and not terms.text.is_empty(),"Funded iron offer lacks readable terms"):
        return
    await screenshot(OS.get_environment("OPENCIV3_SHOP_DESKTOP"))
    root.size = Vector2i(640, 480)
    await frames(7)
    if not check(await click_offer(buy,iron),"Compact pointer could not reach selected iron"): return
    print("Compact viewport ",root.get_visible_rect(), " confirm ",confirm.get_global_rect(), " venue ",venues.get_global_rect(), " lists ",sell.get_global_rect(), " / ",buy.get_global_rect())
    await screenshot(OS.get_environment("OPENCIV3_SHOP_COMPACT"))
    if not check(visible_box(balance) and visible_box(confirm) and visible_box(venues) and visible_box(buy)
            and visible_box(sell) and visible_box(terms),"Compact scroll frame clips core shop controls"):
        return
    await click_at(confirm.get_global_rect().get_center())
    var cleared := view()
    var listing_fee := int(cleared.market_receipts) - int(funded.market_receipts)
    if not check(int(cleared.balance) == income - cost + listing_fee and cleared.treasury == opening.treasury
            and find_offer(buy,"buy") < 0,"Buying at compact size failed or the lease could be duplicated"):
        return
    var receipt := ui.find_child("ShopNotice",true,false) as Label
    if not check(receipt != null and receipt.is_visible_in_tree() and "Iron" in receipt.text and "Ostia" in receipt.text,
            "No visible receipt for the signed lease"): return
    root.size = Vector2i(1050,720)
    await frames(7)
    await screenshot(OS.get_environment("OPENCIV3_SHOP_RECEIPT"))
    print("MARKET SHOP OK · live HUD, local sale, isolated other venue, peer purchase, visible compact controls")
    quit()
