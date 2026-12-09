extends "res://Tests/shared_harbor_standing_smoke.gd"
# Follow the advisor's live quotes from the map to real city production and growth.


func open_recommendation(phrase: String, kind: String) -> Dictionary:
    var rows := ui.find_child("TradeDispatches", true, false) as ItemList
    if not check(rows != null and choose_row(rows,
            func(row): return row.kind == kind and phrase in row.message), "Missing recommendation for " + phrase):
        return {}
    var action := ui.find_child("StandingAction", true, false) as Button
    if not check(not action.disabled and action.text == "Open recommended offer", "Unable to open the recommended offer"):
        return {}
    var row: Dictionary = rows.get_item_metadata(rows.get_selected_items()[0])
    await tap(action)
    var catalogue := ui.find_child("MarketCatalogue", true, false) as ItemList
    if not check(catalogue != null and catalogue.get_selected_items().size() == 1,
            "The advisor did not preselect the offer"):
        return {}
    var offer: Dictionary = catalogue.get_item_metadata(catalogue.get_selected_items()[0])
    if not check(offer.id == row.quote and int(offer.price) == int(row.amount), "The opened offer differs from the advice"):
        return {}
    return offer


func city() -> Dictionary:
    return JSON.parse_string(shell.game.city_interface(0))


func run() -> void:
    root.size = Vector2i(1280, 900)
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    shell = current_scene
    ui = shell.native_interface
    var started: String = shell.open_campaign(OS.get_environment("OPENCIV3_MERCHANT_COAST"))
    if not check(started.is_empty(), started): return
    await frames()
    var opening := city()
    var toast := shell.find_child("MarketDispatchToast", true, false) as Button
    if not check(toast.is_visible_in_tree() and "Swordsman" in toast.text and "food for Ostia" in toast.text,
            "Map did not announce the production and food recommendations: " + toast.text): return
    if not check(opening.production.name == "Swordsman" and opening.production.turns == null,
            "Ostia should start with stalled Swordsman production"): return
    await snap("OPENCIV3_ADVICE_MAP_PNG")
    await tap(toast)
    await snap("OPENCIV3_ADVICE_BOARD_PNG")
    var unfunded := await open_recommendation("Swordsman", "production_advice")
    if unfunded.is_empty(): return
    var commit := ui.find_child("ShopConfirm", true, false) as Button
    if not check(commit.disabled and unfunded.supplier == "China", "The cheapest iron quote should need local trade gold"): return
    var inventory := ui.find_child("SaleInventory", true, false) as ItemList
    for good: String in ["Wines", "Furs"]:
        var sale := choose_row(inventory, func(row): return row.good == good and row.kind == "vendor_sale" and row.enabled)
        if not check(sale, "Missing sale offer for " + good): return
        await tap(commit)
    var desk := ui.find_child("ShopDesk", true, false) as OptionButton
    if not check(pick(desk, "Credit"), "No merchant credit desk"): return
    await frames()
    if not check(view("credit").merchant, "Rome does not hold a merchant charter"): return
    await snap("OPENCIV3_ADVICE_CHARTER_PNG")
    ui.show_harbor_exchange(0, "advice", "map")
    await frames()
    var iron := await open_recommendation("Swordsman", "production_advice")
    if iron.is_empty(): return
    commit = ui.find_child("ShopConfirm", true, false)
    if not check(not commit.disabled and commit.text == "Buy lease", "Funded iron offer unavailable"): return
    await snap("OPENCIV3_ADVICE_IRON_PNG")
    await tap(commit)
    if not check("Iron leased" in str(ui.find_child("ShopNotice", true, false).text)
            and city().production.turns != null, "The lease did not unblock production"): return

    desk = ui.find_child("ShopDesk", true, false)
    if not check(pick(desk, "Trade advisor"), "No link back to trade advice"): return
    await frames()
    var food := await open_recommendation("food for Ostia", "food_advice")
    if food.is_empty(): return
    commit = ui.find_child("ShopConfirm", true, false)
    if not check(not commit.disabled and commit.text == "Order food" and int(food.quantity) == 3,
            "The 3-food order was unavailable"): return
    await snap("OPENCIV3_ADVICE_FOOD_PNG")
    await tap(commit)
    if not check("Food scheduled" in str(ui.find_child("ShopNotice", true, false).text), "Food was not reserved"): return
    await tap(button("Back to map"))
    await end_human_turn()
    var result := city()
    if not check(int(result.population) == int(opening.population) + 1 and int(result.production.stored) > int(opening.production.stored),
            "Ostia did not grow and add shields after the advised trades: " + str(result.production)): return
    shell.open_domestic_city(0)
    await snap("OPENCIV3_ADVICE_CITY_PNG")
    print("Trade recommendations verified from map to purchase: %s gold for Iron, %s gold for food, Ostia grew to %d." %
        [iron.price, food.price, int(result.population)])
    var research_save := OS.get_environment("OPENCIV3_ADVICE_RESEARCH_SAVE")
    if not research_save.is_empty() and not await verify_research(research_save): return
    quit()


func verify_research(path: String) -> bool:
    var opened: String = shell.open_campaign(path)
    if not check(opened.is_empty(), opened): return false
    shell.set_preference("game", "prompt_for_research", false)
    shell.set_unit_animations(false)
    await frames()
    if not check(not view("advice").rows.any(func(row): return "Swordsman" in row.message),
            "Iron Working is not researched yet"): return false
    await end_human_turn()
    if not check("Discovered Iron Working" in shell.turn_report and "Lease Iron to unlock Swordsman" in shell.turn_report,
            "The turn report did not link research to trade advice: " + shell.turn_report): return false
    ui.show_game_menu()
    await frames()
    var report := button("Turn Report (New)")
    if not check(report != null, "Cannot open the new turn report"): return false
    await tap(report)
    await snap("OPENCIV3_ADVICE_RESEARCH_PNG")
    print("Turn report paired the Iron Working discovery with the new trade recommendation.")
    return true
