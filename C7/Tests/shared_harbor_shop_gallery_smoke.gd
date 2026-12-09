extends SceneTree
# Confirm the same on-screen trade in the authored campaign, with optional screenshots.

func _initialize() -> void: run.call_deferred()


func expect(ok: bool, message: String) -> bool:
    if not ok:
        push_error(message)
        quit(1)
    return ok


func frames(n := 3) -> void:
    for _i in n: await process_frame


func click(point: Vector2) -> void:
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


func good_at(list: ItemList, good: String, kind: String, abstract := true) -> int:
    for i in list.item_count:
        var r: Dictionary = list.get_item_metadata(i)
        if r.good == good and r.kind == kind and bool(r.abstract) == abstract:
            return i
    return -1


func select(list: ItemList, index: int) -> void:
    list.select(index)
    list.ensure_current_is_visible()
    await frames()
    list.deselect_all()
    await click(list.global_position + list.get_item_rect(index).get_center() - Vector2(0, list.get_v_scroll_bar().value))


func snap(name: String) -> void:
    var output := OS.get_environment(name)
    if not output.is_empty() and DisplayServer.get_name() != "headless":
        await frames()
        await RenderingServer.frame_post_draw
        root.get_texture().get_image().save_png(output)


func run() -> void:
    root.size = Vector2i(1050, 720)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var shell := current_scene
    var err: String = shell.open_campaign(OS.get_environment("OPENCIV3_MERCHANT_COAST"))
    if not expect(err.is_empty(), err): return
    await frames()
    var toolbar := shell.find_child("OpenHarborExchange", true, false) as Button
    await click(toolbar.get_global_rect().get_center())
    var ui: Control = shell.native_interface
    var board := ui.find_child("HarborMarketplace", true, false) as Control
    if not expect(board != null, "Map toolbar did not open the shop"): return
    var left := board.find_child("SaleInventory", true, false) as ItemList
    var right := board.find_child("MarketCatalogue", true, false) as ItemList
    var submit := ui.find_child("ShopConfirm", true, false) as Button
    var coins := board.find_child("MarketBalance", true, false) as Label
    var summary := board.find_child("ShopDetails", true, false) as Label
    var wine := good_at(left,"Wines","vendor_sale")
    var fur := good_at(left,"Furs","vendor_sale")
    var iron := good_at(right,"Iron","purchase")
    if not expect(coins.text == "0 gold" and mini(mini(wine,fur),iron) >= 0, "Opening offers are missing"): return
    var premium := int(right.get_item_metadata(iron).price)
    await select(right, iron)
    if not expect(submit.disabled and str(premium) in summary.text, "Unfunded premium route did not report the shortfall: " + summary.text): return
    var proceeds := int(left.get_item_metadata(wine).price)
    await select(left, wine)
    if not expect(not submit.disabled, "Wine bid inaccessible by pointer"): return
    await snap("OPENCIV3_TEST_SHOP_OPEN_PNG")
    await click(submit.get_global_rect().get_center())
    if not expect(coins.text == str(proceeds) + " gold", "Wine sale did not credit its quote"): return
    fur = good_at(left,"Furs","vendor_sale")
    proceeds += int(left.get_item_metadata(fur).price)
    await select(left, fur)
    await click(submit.get_global_rect().get_center())
    if not expect(coins.text == str(proceeds) + " gold", "Fur sale did not credit its quote"): return
    iron = good_at(right,"Iron","purchase")
    premium = int(right.get_item_metadata(iron).price)
    await select(right, iron)
    if not expect(not submit.disabled and "Buy lease" == submit.text, "Funded premium route unavailable"): return
    await snap("OPENCIV3_TEST_SHOP_DESKTOP_PNG")
    root.size = Vector2i(640, 480)
    await frames(5)
    if not expect(root.get_visible_rect().encloses(left.get_global_rect()) and root.get_visible_rect().encloses(right.get_global_rect())
            and root.get_visible_rect().encloses(submit.get_global_rect()), "Campaign compact layout overflowed"): return
    await snap("OPENCIV3_TEST_SHOP_COMPACT_PNG")
    await click(submit.get_global_rect().get_center())
    if not expect(coins.text == str(proceeds - premium) + " gold" and submit.disabled, "Compact confirmation did not spend the premium quote once"): return
    print("Authored harbor shop verified · funded the premium iron lease at both native resolutions")
    quit()
