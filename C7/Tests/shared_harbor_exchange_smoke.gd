extends SceneTree
# Even a city with a rich treasury needs local sale proceeds at its market.
func _initialize() -> void:
    run.call_deferred()

func check(ok: bool, message:String) -> bool:
    if not ok:
        push_error(message)
        quit(1)
    return ok

func run() -> void:
    root.size = Vector2i(1050,720)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    var fixture := OS.get_environment("OPENCIV3_TEST_HARBOR_SAVE")
    if not check(FileAccess.file_exists(fixture),"Missing legacy wealth-only harbor fixture"): return
    var opened: String = shell.open_campaign(fixture)
    if not check(opened.is_empty(), opened): return
    var ui: Control = shell.native_interface
    ui.show_game_menu()
    var exchange: Button
    for button: Button in ui.find_children("*","Button",true,false):
        if button.text in ["Harbor Exchange","Marketplace","Market"]: exchange = button
    if not check(exchange != null,"Missing market in game menu"): return
    exchange.pressed.emit()
    await process_frame
    var shop := ui.find_child("HarborMarketplace",true,false)
    if not check(shop != null,"Menu did not open shop"): return
    var catalogue := shop.find_child("MarketCatalogue",true,false) as ItemList
    var money := shop.find_child("MarketBalance",true,false) as Label
    if not check(catalogue != null and catalogue.item_count > 0 and "0" in money.text,"Legacy fixture lost its merchant stock or inherited a nonzero wallet"): return
    for i in catalogue.item_count:
        var item: Dictionary = catalogue.get_item_metadata(i)
        if not check(not item.enabled and not str(item.reason).is_empty(),"Unfunded catalog row can spend treasury"): return
    root.size = Vector2i(640,480)
    for i in 6: await process_frame
    var confirm := ui.find_child("ShopConfirm",true,false) as Button
    if not check(root.get_visible_rect().encloses(confirm.get_global_rect()),"Confirm button outside small viewport"): return
    print("EXCHANGE OK · ordinary save, zero initial market balance, premium stock and readable buying restrictions")
    quit()
