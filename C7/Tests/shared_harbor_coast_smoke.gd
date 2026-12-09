extends SceneTree
# Tour the human opening, the sale and order workflow, credit, ledger and harvest from the native UI.

func _initialize() -> void:
    run.call_deferred()

func check(ok: bool, message: String) -> bool:
    if not ok:
        push_error(message)
        quit(1)
    return ok

func caption(parent: Node, pattern: String) -> Button:
    for button: Button in parent.find_children("*","Button",true,false):
        if button.is_visible_in_tree() and pattern.to_lower() in button.text.to_lower():
            return button
    return null

func choose(items: ItemList, kind: String, good: String, qty := 1, supplier := "") -> bool:
    for i in items.item_count:
        var row: Dictionary = items.get_item_metadata(i)
        if row.get("enabled",false) and row.kind == kind and row.good == good and int(row.quantity) == qty and (supplier.is_empty() or row.supplier == supplier):
            items.select(i)
            items.item_selected.emit(i)
            return true
    return false

func aux(gui: Control, index: int) -> void:
    var picker := gui.find_child("ShopDesk",true,false) as OptionButton
    picker.select(index)
    picker.item_selected.emit(index)
    await process_frame

func run() -> void:
    root.size = Vector2i(1050,720)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    var start := shell.find_child("MerchantCoast",true,false) as Button
    if not check(start != null and start.is_visible_in_tree(),"Missing Merchant Coast on main menu"):
        return
    start.pressed.emit()
    var gui: Control = shell.native_interface
    var open := caption(gui,"Open Harbor Exchange")
    if open == null: open = caption(gui,"Open market")
    if not check(open != null,"Missing scenario briefing"):
        return
    open.pressed.emit()
    await process_frame
    var shop := gui.find_child("HarborMarketplace",true,false)
    if not check(shop != null, "Briefing did not open the shop"):
        return
    var inventory := shop.find_child("SaleInventory",true,false) as ItemList
    if not check(choose(inventory,"vendor_sale","Wines"),"Cannot sell surplus wine at the opening"):
        return
    var commit := gui.find_child("ShopConfirm",true,false) as Button
    commit.pressed.emit()
    await process_frame
    var catalogue := shop.find_child("MarketCatalogue",true,false) as ItemList
    if not check(choose(catalogue,"food","Food",3,"China"),"No inland grain shipment to Ostia"):
        return
    commit.pressed.emit()
    await process_frame
    var before: Dictionary = JSON.parse_string(shell.game.advisor_interface("harbor-exchange",'{"page":"shop","venue":0,"city":0}'))
    if not check(int(before.held) > 0 and before.pending == 1,"Food purchase did not reserve a price"):
        return
    await aux(gui,1)
    var quotes := gui.find_child("Quotes",true,false) as ItemList
    var submit := gui.find_child("ClearTrade",true,false) as Button
    if not check(quotes != null and quotes.item_count > 0 and not submit.disabled,"No lending opportunity"):
        return
    submit.pressed.emit()
    var notice := gui.find_child("ExchangeNotice",true,false) as Label
    if not check("funded" in notice.text,"Loan pair did not clear"):
        return
    var ledger: Dictionary = JSON.parse_string(shell.game.advisor_interface("harbor-exchange",'{"page":"ledger"}'))
    if not check(ledger.rows.any(func(row): return "You owe" in row.label)
            and ledger.rows.any(func(row): return "owes you" in row.label)
            and ledger.rows.any(func(row): return row.action == "Cancel food order"), "Missing debt or held food in ledger"):
        return
    shell.game.command("end")
    var harvested: Dictionary = JSON.parse_string(shell.game.advisor_interface("harbor-exchange",'{"page":"shop","venue":0,"city":0}'))
    var receipts: Dictionary = JSON.parse_string(shell.game.advisor_interface("harbor-exchange",'{"page":"ledger"}'))
    if not check(harvested.held == 0 and harvested.pending == 0
            and receipts.rows.any(func(row):return "food to Ostia" in str(row.label)),"Order did not reach the city at harvest"):
        return
    print("MERCHANT COAST OK · briefing, sale at Ostia, inland food order and harvest, matched credit and ledger")
    quit()
