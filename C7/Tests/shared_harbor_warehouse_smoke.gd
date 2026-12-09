extends "res://Tests/shared_harbor_standing_smoke.gd"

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
    var venue := ui.find_child("ShopVenue",true,false) as OptionButton
    if not check(pick(venue,"Luoyang"),"Cannot visit Luoyang’s market"): return
    var inventory := ui.find_child("SaleInventory",true,false) as ItemList
    if not check(choose_row(inventory,
            func(r): return r.get("good") == "Wines" and r.get("kind") == "vendor_sale"),
            "No Wines shipment to fund the wholesale purchase"): return
    await tap(ui.find_child("ShopConfirm",true,false))
    var desk := ui.find_child("ShopDesk",true,false) as OptionButton
    if not check(pick(desk,"Warehouse"),"No Warehouse in the exchange menu"): return
    await frames()
    var quotes := ui.find_child("Quotes",true,false) as ItemList
    var selected := false
    for i in quotes.item_count:
        if "Iron" in quotes.get_item_text(i) and "Luoyang → Ostia" in quotes.get_item_text(i):
            quotes.select(i)
            quotes.item_selected.emit(i)
            selected = true
            break
    if not check(selected,"No Iron quote from Luoyang for the host’s warehouse"): return
    var confirm := ui.find_child("ClearTrade",true,false) as Button
    if not check(not confirm.disabled and confirm.text == "Buy and stock","Wholesale lot was not funded"): return
    root.size = Vector2i(640, 480)
    await frames(6)
    if not check(root.get_visible_rect().encloses(confirm.get_global_rect()),"Warehouse controls are clipped"): return
    await tap(confirm)
    var receipt := ui.find_child("ExchangeNotice",true,false) as Label
    if not check("Iron stocked at Ostia" in receipt.text, "Missing warehouse receipt"): return
    var state := view("warehouse")
    var in_stock := false
    for record: Dictionary in state.rows:
        if "Iron · Ostia · For sale" in record.label and "Luoyang" in record.details:
            in_stock = true
    if not check(in_stock,"Stock purchase did not enter Ostia’s warehouse"): return
    if not check(int(view("orders").available) == 0,"The wholesale purchase moved local gold into Ostia"): return
    await snap("OPENCIV3_WAREHOUSE_PNG")
    print("WAREHOUSE OK · sold at Luoyang, paid for Iron and delivery there, stocked Ostia")
    quit()
