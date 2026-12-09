extends SceneTree

var shell: Node
var ui: Control


func _initialize() -> void:
    run.call_deferred()


func check(condition: bool, message: String) -> bool:
    if not condition:
        push_error(message)
        quit(1)
    return condition


func frames(count := 3) -> void:
    for _i in count:
        await process_frame


func click(control: Control) -> void:
    await frames()
    var location := control.get_global_rect().get_center()
    var motion := InputEventMouseMotion.new()
    motion.position = location
    root.push_input(motion, true)
    for pressed in [true, false]:
        var event := InputEventMouseButton.new()
        event.button_index = MOUSE_BUTTON_LEFT
        event.position = location
        event.pressed = pressed
        root.push_input(event, true)
    await frames()


func key(code: Key, ctrl := false) -> void:
    for pressed in [true, false]:
        var event := InputEventKey.new()
        event.keycode = code
        event.physical_keycode = code
        event.ctrl_pressed = ctrl
        event.pressed = pressed
        root.push_input(event, true)
    await frames()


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
    # Open from the HUD with actual pointer input, exactly as a player would.
    if ui.visible and ui.find_child("MenuTitle", true, false).text == "Science Advisor":
        await key(KEY_ESCAPE)
    var toolbar := shell.find_child("OpenHarborExchange", true, false) as Button
    if not check(toolbar != null and toolbar.is_visible_in_tree(), "Missing Exchange toolbar button"):
        return
    await click(toolbar)
    var shop := ui.find_child("HarborMarketplace",true,false) as Control
    if not check(shop != null, "Map button did not open the shop"):
        return
    var venue := shop.find_child("ShopVenue",true,false) as OptionButton
    var dest := shop.find_child("ShopDestination",true,false) as OptionButton
    var initial_city := dest.get_selected_id()
    if not check(venue.item_count > 1 and dest.item_count > 1,"Missing venue or destination selector"):
        return
    var desk := shop.find_child("ShopDesk",true,false) as OptionButton
    desk.select(2)
    desk.item_selected.emit(2)
    await frames()
    var entries := ui.find_child("Quotes",true,false) as ItemList
    if not check(entries != null,"Could not open ledger from shop"):
        return
    var back: Button
    for b: Button in ui.find_children("*","Button",true,false):
        if b.is_visible_in_tree() and "back to market" in b.text.to_lower():
            back = b
    if not check(back != null, "Auxiliary desk needs a return to the selected market"):
        return
    await click(back)
    dest = ui.find_child("ShopDestination",true,false) as OptionButton
    if not check(dest != null and dest.get_selected_id() == initial_city, "Return from ledger lost receiving city"):
        return
    await key(KEY_ESCAPE)
    if not check(not ui.visible, "Escape did not return to map"):
        return
    await key(KEY_T, true)
    if not check(ui.visible and ui.find_child("HarborMarketplace",true,false) != null,"Ctrl+T did not reopen market"):
        return
    await key(KEY_ESCAPE)
    shell.open_domestic_city(initial_city-1)
    await frames()
    var city_link := ui.find_child("CityHarborExchange",true,false) as Button
    if not check(city_link != null,"City screen lacks exchange link"):
        return
    var scroll: ScrollContainer = ui.get_node("MenuFrame").scroll_body()
    scroll.ensure_control_visible(city_link)
    await click(city_link)
    dest = ui.find_child("ShopDestination",true,false) as OptionButton
    if not check(dest != null and dest.get_selected_id() == initial_city,"City did not request its own delivery destination"):
        return
    await key(KEY_ESCAPE)
    if not check(ui.displayed_city == initial_city-1,"Escape did not return to originating city"):
        return
    ui.close_city()
    await frames()
    print("MARKET CONTROLS OK · mouse, shortcut, city-specific entry, ledger round trip, return to city or map")
    quit()
