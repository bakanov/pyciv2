extends Node

var interface: Control
var menu: CenterContainer
var terms: Dictionary
var kind: OptionButton
var amount: SpinBox
var fee: SpinBox
var duration: SpinBox
var city: OptionButton
var rival: OptionButton
var amount_label: Label
var rows := {}
var description: Label
var sign_button: Button
var quote := {}


func build(host: Control, frame: CenterContainer, data: Dictionary, preferred: String) -> void:
    interface = host
    menu = frame
    terms = data
    menu.body.add_child(menu.label("Your reputation %d · %s %d" % [terms.your_standing, terms.name, terms.standing]))
    var attitude := str(terms.get("attitude", ""))
    if not attitude.is_empty():
        menu.body.add_child(menu.label("Negotiating stance · " + attitude))
    for treaty in terms.active:
        menu.body.add_child(menu.label(str(treaty)))
    menu.action(menu.footer, "Back to Diplomacy", interface.shell.show_diplomacy.bind(str(terms.name)))
    if terms.kinds.is_empty():
        menu.body.add_child(menu.label("No experimental agreements are available."))
        return

    kind = OptionButton.new()
    kind.name = "TreatyKind"
    for option in terms.kinds:
        var index := kind.item_count
        kind.add_item(str(option[1]))
        kind.set_item_metadata(index, str(option[0]))
        if option[0] == preferred:
            kind.select(index)
    if kind.selected < 0:
        kind.select(0)
    row("kind", "Agreement", kind)
    amount = spinner("TreatyGold", 0, 0, 0)
    amount_label = row("amount", "Gold", amount)
    fee = spinner("TreatyInterest", 0, 100, 20)
    fee.suffix = "%"
    row("fee", "Interest", fee)
    duration = spinner("TreatyDuration", 1, 100, 18)
    row("duration", "Turns", duration)
    city = select_options("TreatyCity", terms.cities)
    row("city", "City", city)
    rival = select_options("TreatyTarget", terms.targets)
    row("rival", "Common opponent", rival)
    description = menu.label("")
    description.name = "TreatyQuote"
    menu.body.add_child(description)
    menu.action(menu.footer, "Quote Terms", request_quote)
    sign_button = menu.action(menu.footer, "Sign Agreement", sign_agreement)
    sign_button.name = "SignTreaty"
    kind.item_selected.connect(func(_index): update_kind())
    for control in [amount, fee, duration]:
        control.value_changed.connect(func(_value): invalidate_quote())
    for control in [city, rival]:
        control.item_selected.connect(func(_index): invalidate_quote())
    update_kind()


func row(key: String, title: String, control: Control) -> Label:
    var container := HBoxContainer.new()
    var label: Label = menu.label(title)
    label.custom_minimum_size.x = 150
    container.add_child(label)
    control.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    container.add_child(control)
    menu.body.add_child(container)
    rows[key] = container
    return label


func spinner(node_name: String, minimum: int, maximum: int, start: int) -> SpinBox:
    var control := SpinBox.new()
    control.name = node_name
    control.min_value = minimum
    control.max_value = maximum
    control.value = start
    control.step = 1
    return control


func select_options(node_name: String, options: Array) -> OptionButton:
    var control := OptionButton.new()
    control.name = node_name
    for entry in options:
        var index := control.item_count
        control.add_item(str(entry[1]))
        control.set_item_metadata(index, int(entry[0]))
    return control


func selected_kind() -> String:
    return str(kind.get_item_metadata(kind.selected))


func update_kind() -> void:
    var agreement := selected_kind()
    var loan := agreement in ["loan", "lend"]
    rows.fee.visible = loan
    rows.duration.visible = agreement != "peace"
    rows.city.visible = agreement == "peace"
    rows.rival.visible = agreement == "joint_war"
    amount_label.text = "Principal" if loan else "Gold you pay"
    amount.min_value = 1 if loan else -int(terms.partner_gold)
    amount.max_value = int(terms.partner_gold) if agreement == "loan" else int(terms.gold)
    amount.value = mini(80, int(amount.max_value)) if loan else 0
    duration.value = 24 if loan else 18
    if not loan:
        amount_label.text = "Gold you pay (− to request)"
    invalidate_quote()


func invalidate_quote() -> void:
    quote.clear()
    sign_button.disabled = true
    description.text = ""


func draft() -> Dictionary:
    return {
        "kind": selected_kind(), "partner": int(terms.partner), "turn": int(terms.turn),
        "gold": int(amount.value), "fee": int(fee.value), "duration": int(duration.value),
        "city": int(city.get_item_metadata(city.selected)) if city.selected >= 0 else 0,
        "target": int(rival.get_item_metadata(rival.selected)) if rival.selected >= 0 else 0,
    }


func request_quote() -> void:
    var result: Dictionary = JSON.parse_string(interface.shell.game.advisor_interface("experimental-quote", JSON.stringify(draft())))
    quote = result
    description.text = str(result.get("error", result.get("description", "")))
    if not result.get("accepted", false) and not result.has("error"):
        description.text += "\nThe other civilization declined these terms."
    sign_button.disabled = not result.get("accepted", false)


func sign_agreement() -> void:
    var proposal := draft()
    proposal["quoted_repayment"] = int(quote["repayment"])
    var result: String = interface.shell.game.command("experimental-treaty " + JSON.stringify(proposal))
    interface.shell.status.text = result
    if result.begins_with("Treaty signed"):
        interface.show_treaty_agreement(str(terms.name), str(quote["description"]))
    else:
        invalidate_quote()
        description.text = result.get_slice("\n", 0)
