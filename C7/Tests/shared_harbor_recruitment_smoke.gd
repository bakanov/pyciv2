extends "res://Tests/shared_harbor_standing_smoke.gd"
# Open a Merchant Coast fixture with Ostia designated and a funded national treasury.

func run() -> void:
    root.size = Vector2i(1050, 720)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    shell = current_scene
    ui = shell.native_interface
    var started: String = shell.open_campaign(OS.get_environment("OPENCIV3_TEST_RECRUITMENT_SAVE"))
    if not check(started.is_empty(), started): return
    await frames()
    await tap(shell.find_child("OpenHarborExchange", true, false))
    var desk := ui.find_child("ShopDesk", true, false) as OptionButton
    if not check(desk != null and pick(desk, "Recruit units"), "The Exchange has no recruitment desk"): return
    await frames()
    var quotes := ui.find_child("Quotes", true, false) as ItemList
    var destination := ui.find_child("Destination", true, false) as OptionButton
    if not check(pick(destination, "Ostia"), "Ostia is missing from the arrival ports"): return
    var prices := {}
    for row: Dictionary in view("recruitment").rows:
        if row.group == "Samurai" and row.origin == "Japan":
            prices[str(row.label).get_slice(" ", 0)] = int(row.price)
    if not check(prices.has_all(["Elite", "Veteran"]) and prices.Elite > prices.Veteran,
            "Japan's Samurai is missing or incorrectly priced"): return
    if not check(choose_row(quotes, func(row): return row.label.begins_with("Elite Samurai")),
            "The list did not show an Elite Samurai"): return
    var confirm := ui.find_child("ClearTrade", true, false) as Button
    if not check(not confirm.disabled and confirm.text == "Recruit unit", "The recruit cannot be confirmed"): return
    var breakdown := ui.find_child("PriceBreakdown", true, false) as Button
    await tap(breakdown)
    await snap("OPENCIV3_RECRUITMENT_PNG")
    root.size = Vector2i(640, 480)
    await frames(6)
    if not check(root.get_visible_rect().encloses(confirm.get_global_rect()),
            "The recruitment confirmation is clipped at 640 × 480"): return
    var starting_gold := int(view("recruitment").treasury)
    await tap(confirm)
    var notice := ui.find_child("ExchangeNotice", true, false) as Label
    if not check("Elite Samurai at Ostia" in notice.text and confirm.disabled,
            "The recruit did not arrive or the action remained armed"): return
    if not check(int(view("recruitment").treasury) == starting_gold - prices.Elite,
            "The treasury was charged incorrectly"): return
    if not check(elite_in_ostia(), "The Elite Pikeman is missing from Ostia's garrison"): return
    var save_path := "user://recruitment-%d.c7py" % OS.get_process_id()
    var saved: String = shell.game.save_game(save_path)
    if not check(saved.begins_with("Saved"), saved): return
    var loaded: String = shell.open_campaign(save_path)
    if not check(loaded.is_empty() and elite_in_ostia(), "The recruit's rank did not survive the Python save"): return
    print("Recruitment verified through the Exchange, treasury, garrison, and Python save.")
    quit()


func elite_in_ostia() -> bool:
    var city: Dictionary = JSON.parse_string(shell.game.city_interface(0))
    return city.garrison.any(func(unit: Dictionary): return unit.name == "Samurai" and int(unit.max_hp) == 5)
