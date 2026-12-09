extends SceneTree
# Drive the actual Merchant Coast campaign. No automated player controls the human civilization.

var shell: Node
var ui: Control

func _initialize() -> void: run.call_deferred()

func check(ok: bool, message: String) -> bool:
    if not ok:
        push_error(message)
        quit(1)
    return ok

func frames(n := 3) -> void:
    for _i in n: await process_frame

func tap(control: Control) -> void:
    var center := control.get_global_rect().get_center()
    var move := InputEventMouseMotion.new()
    move.position = center
    root.push_input(move, true)
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.position = center
        event.button_index = MOUSE_BUTTON_LEFT
        event.pressed = pressed
        root.push_input(event, true)
    await frames()

func pick(options: OptionButton, text: String) -> bool:
    for i in options.item_count:
        if text in options.get_item_text(i):
            options.select(i)
            options.item_selected.emit(i)
            return true
    return false

func type_limit(spin: SpinBox, value: String) -> void:
    var field := spin.get_line_edit()
    await tap(field)
    field.select_all()
    field.delete_text(0, field.text.length())
    field.insert_text_at_caret(value)
    spin.apply()
    await frames()


func view(page: String) -> Dictionary:
    return JSON.parse_string(shell.game.advisor_interface("harbor-exchange", JSON.stringify({"page":page,"venue":0,"city":0})))

func button(caption: String) -> Button:
    for b: Button in ui.find_children("*", "Button", true, false):
        if b.text == caption and b.is_visible_in_tree(): return b
    return null

func choose_row(list: ItemList, predicate: Callable) -> bool:
    for i in list.item_count:
        if predicate.call(list.get_item_metadata(i)):
            list.select(i)
            list.ensure_current_is_visible()
            list.item_selected.emit(i)
            return true
    return false

func snap(key: String) -> void:
    if not OS.get_environment(key).is_empty() and DisplayServer.get_name() != "headless":
        await frames()
        await RenderingServer.frame_post_draw
        root.get_texture().get_image().save_png(OS.get_environment(key))

func end_human_turn() -> void:
    await tap(shell.next_turn_button)
    # Optional domestic and diplomacy decisions use the same buttons as a player.
    for _i in 8:
        await frames(3)
        if not ui.visible: break
        var action: Button = button("End Turn")
        if action == null: action = button("Decline")
        if action == null: action = button("Continue")
        if action == null: break
        await tap(action)
    shell.refresh_unit_hud()
    await frames(4)


func run() -> void:
    root.size = Vector2i(1050, 720)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    shell = current_scene
    ui = shell.native_interface
    var started: String = shell.open_campaign(OS.get_environment("OPENCIV3_MERCHANT_COAST"))
    if not check(started.is_empty(), started): return
    await frames()
    await tap(shell.find_child("OpenHarborExchange",true,false))
    var inventory := ui.find_child("SaleInventory",true,false) as ItemList
    if not check(inventory != null and choose_row(inventory,
            func(r): return r.get("good") == "Wines" and r.get("kind") == "vendor_sale"), "Could not fund Ostia market"): return
    await tap(ui.find_child("ShopConfirm",true,false))
    var desk := ui.find_child("ShopDesk",true,false) as OptionButton
    if not check(pick(desk,"Market orders"),"Marketplace does not link to standing orders"): return
    await frames()
    var board := ui.find_child("MarketOrders",true,false) as Control
    if not check(board != null and board.is_visible_in_tree(), "Missing order book"): return
    var opening_gold := int(view("orders").available)
    var side := board.find_child("OrderSide",true,false) as OptionButton
    var goods := board.find_child("OrderGood",true,false) as OptionButton
    var spin := board.find_child("OrderLimit",true,false) as SpinBox
    var post := board.find_child("PostMarketOrder",true,false) as Button
    var rows := board.find_child("StandingListings",true,false) as ItemList
    var cancel := ui.find_child("StandingAction",true,false) as Button
    if not check(pick(side,"Buy") and pick(goods,"Iron"),"Missing iron bid composer: " + str(view("orders").get("status",""))): return
    await type_limit(spin, "7")
    await tap(post)
    if not check(choose_row(rows,func(r):return r.mine and "Iron" in str(r.label)), "Seven-gold bid never appeared: " + str(board.find_child("OrderNotice",true,false).text) + " (entered " + str(spin.value) + ")"): return
    if not check(not cancel.disabled and int(view("orders").available) == opening_gold - 7, "Bid deposit did not reserve 7 gold from Ostia. Available %s, cancel %s, rows %s" % [view("orders").available,cancel.disabled,view("orders").rows]): return
    await tap(cancel)
    if not check(int(view("orders").available) == opening_gold, "Cancelling did not release bid escrow"): return
    if not check(pick(side,"Sell") and pick(goods,"Furs"),"Missing outbound fur listing"): return
    await type_limit(spin, "57")
    await tap(post)
    if not check(choose_row(rows,func(r):return r.mine and "Furs" in str(r.label)),"Fur offer missing from the order book"): return
    await snap("OPENCIV3_STANDING_ORDERS_PNG")
    root.size = Vector2i(640, 480)
    await frames(5)
    for control: Control in [side, goods, spin, post, rows, cancel, button("Back to map")]:
        if not check(root.get_visible_rect().grow(1).encloses(control.get_global_rect()), "Compact order controls outside viewport: %s %s, body %s, footer %s, book %s" % [control.name,control.get_global_rect(),side.get_global_rect(),cancel.get_global_rect(),board.get_global_rect()]): return
    await snap("OPENCIV3_STANDING_COMPACT_PNG")
    root.size = Vector2i(1050, 720)
    await frames(4)
    await tap(button("Back to map"))
    if not check(not ui.visible, "Order board did not return to map"): return
    await tap(shell.find_child("OpenHarborExchange",true,false))
    desk = ui.find_child("ShopDesk",true,false)
    if not check(pick(desk,"Credit"),"Marketplace does not link to credit"): return
    await frames()
    var quotes := ui.find_child("Quotes",true,false) as ItemList
    var use_loan := false
    for i in quotes.item_count:
        if "to Carthage at Ostia" in quotes.get_item_text(i) and "if repaid" not in quotes.get_item_text(i):
            quotes.select(i)
            quotes.item_selected.emit(i)
            use_loan = true
            break
    if not check(use_loan,"No Ostia credit quote for Carthage"): return
    await tap(ui.find_child("ClearTrade",true,false))
    var credit_notice := ui.find_child("ExchangeNotice",true,false) as Label
    if not check("credited" in credit_notice.text and "Ostia" in credit_notice.text,
            "The credit desk did not fund a local account"): return
    await tap(button("Back to map"))
    for _i in range(6):
        await end_human_turn()
    var badge := shell.find_child("OpenTradeAdvice",true,false) as Button
    if not check(badge != null and badge.is_visible_in_tree(), "New foreign market activity did not reach the map: " + str(view("advice").get("rows",[]))): return
    if not check(not badge.tooltip_text.is_empty(), "Map badge has no dispatch summary"): return
    var toast := shell.find_child("MarketDispatchToast",true,false) as Button
    if not check(toast.is_visible_in_tree() and "TRADE ADVISOR" in toast.text, "Arrival or fill did not appear on the map"): return
    await snap("OPENCIV3_MAP_TRADE_DISPATCH_PNG")
    var announced: int = shell.hud_notice_until
    shell.refresh_unit_hud()
    if not check(announced == shell.hud_notice_until, "The same unread event restarted the HUD notification"): return
    await tap(toast)
    var dispatches := ui.find_child("TradeDispatches",true,false) as ItemList
    if not check(dispatches != null and dispatches.item_count > 0, "Map badge did not open the dispatch history"): return
    var count := dispatches.item_count
    if not check(not badge.visible, "Opening dispatch history did not clear the badge"): return
    var go := ui.find_child("StandingAction",true,false) as Button
    if not check(choose_row(dispatches,func(r):return int(r.get("venue",-1)) >= 0) and not go.disabled, "No dispatch linked to a market"): return
    await snap("OPENCIV3_TRADE_DISPATCHES_PNG")
    await tap(go)
    if not check(ui.find_child("MarketOrders",true,false) != null or ui.find_child("HarborMarketplace",true,false) != null,
            "Dispatch did not open a market or order book"): return
    await snap("OPENCIV3_PUBLIC_BOOK_PNG")
    await tap(button("Back to map"))
    shell.refresh_unit_hud()
    if not check(not badge.visible, "Dismissed dispatch reappeared from a cached map snapshot"): return
    ui.show_advisors()
    await frames()
    await tap(button("Trade advisor"))
    dispatches = ui.find_child("TradeDispatches",true,false)
    if not check(dispatches != null and dispatches.item_count == count, "History was lost on reopening via Advisors"): return
    await tap(button("Back to advisors"))
    await tap(button("Back"))
    await tap(button("Resume Game"))
    await end_human_turn()
    var good := "Iron"
    if not check(badge.is_visible_in_tree(), "Foreign match did not trigger a new dispatch"): return
    await tap(badge)
    dispatches = ui.find_child("TradeDispatches",true,false)
    if not check(choose_row(dispatches,func(r):return r.get("kind") == "filled" and good in str(r.label)), "Chosen cargo did not fill: " + good + " / " + str(view("advice").get("rows",[]))): return
    await snap("OPENCIV3_TRADE_DISPATCHES_PNG")
    await tap(ui.find_child("StandingAction",true,false))
    board = ui.find_child("MarketOrders",true,false)
    rows = board.find_child("StandingListings",true,false)
    if not check(choose_row(rows,func(r):return r.get("kind") == "contract") and float(view("orders").commission_collected) > 0,
            "No visible active contract or treasury commission"): return
    await snap("OPENCIV3_PUBLIC_BOOK_PNG")
    print("Standing market UI verified · bid and reserve, cancel, post a resource offer, map alert, local credit, acknowledged history and treasury commission")
    quit()
