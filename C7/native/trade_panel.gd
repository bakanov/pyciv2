extends Node

var interface: Control
var menu: CenterContainer
var data: Dictionary
var columns: HBoxContainer
var sides: Dictionary
var peace: CheckButton
var passage: CheckButton
var embargo: OptionButton
var suggest: Button
var submit: Button
var value: Label
var feedback: Label
var initial_command: String
var preview_pending := false


func build(host: Control, frame: CenterContainer, terms: Dictionary) -> void:
    interface = host
    menu = frame
    data = terms
    peace = add_check("Peace Treaty", data.at_war)
    passage = add_check("Mutual Right of Passage", data.passage_allowed)
    embargo = OptionButton.new()
    embargo.fit_to_longest_item = false
    embargo.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    embargo.add_item("No Trade Embargo")
    embargo.set_item_metadata(0, -1)
    for row in data.embargoes:
        embargo.add_item("Embargo " + str(row[1]))
        embargo.set_item_metadata(embargo.item_count - 1, int(row[0]))
    embargo.visible = embargo.item_count > 1
    menu.style_button(embargo)
    menu.body.add_child(embargo)
    embargo.item_selected.connect(queue_preview.unbind(1))

    columns = HBoxContainer.new()
    columns.add_theme_constant_override("separation", 14)
    menu.body.add_child(columns)
    sides = {
        "give": add_side("Give", "You Offer", data.give),
        "receive": add_side("Receive", "You Receive", data.receive),
    }

    value = menu.label("")
    menu.body.add_child(value)
    suggest = menu.action(menu.body, "Suggest Terms", suggest_terms)
    var footer := VBoxContainer.new()
    footer.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    menu.footer.add_child(footer)
    feedback = menu.label("")
    feedback.name = "TradeFeedback"
    feedback.max_lines_visible = 3
    feedback.mouse_filter = Control.MOUSE_FILTER_PASS
    feedback.hide()
    footer.add_child(feedback)
    var actions := HBoxContainer.new()
    footer.add_child(actions)
    menu.action(actions, "Reject Offer" if data.incoming else "Back to Diplomacy", cancel)
    submit = menu.action(actions, "Propose Agreement", propose)
    submit.name = "TradeSubmit"
    fit_portrait()
    fill(data.draft)
    initial_command = draft_command()
    preview()


func fit_portrait() -> void:
    var portrait := menu.body.get_node_or_null("DiplomacyPortrait") as TextureRect
    if portrait == null:
        return
    var caption := menu.body.get_node_or_null("DiplomacyLeader") as Label
    if caption != null:
        portrait.tooltip_text = caption.text
    var update := func():
        var compact := menu.size.x < 520.0 or menu.size.y < 520.0
        var target: Container = menu.header if compact else menu.body
        if portrait.get_parent() != target:
            portrait.reparent(target, false)
            if not compact:
                target.move_child(portrait, 0)
        portrait.custom_minimum_size = Vector2(56, 56) if compact else Vector2(0, 164)
        if caption != null:
            caption.visible = not compact
    menu.resized.connect(update, Object.CONNECT_DEFERRED)
    update.call_deferred()


func add_check(caption: String, shown: bool) -> CheckButton:
    var check := CheckButton.new()
    check.text = caption
    check.visible = shown
    menu.style_button(check)
    menu.body.add_child(check)
    check.toggled.connect(queue_preview.unbind(1))
    return check


func add_side(prefix: String, caption: String, options: Dictionary) -> Dictionary:
    var column := VBoxContainer.new()
    column.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    column.add_theme_constant_override("separation", 6)
    columns.add_child(column)
    column.add_child(menu.label(caption, 18))
    var gold := add_payment(column, prefix + "Gold", "Gold", int(options.gold))
    var recurring := add_payment(column, prefix + "GoldPerTurn", "Gold per turn", int(options.gold_per_turn))
    if int(data.duration) > 0:
        recurring.tooltip_text = "Trade term: %d turns" % int(data.duration)

    var entries := ItemList.new()
    entries.name = prefix + "TradeGoods"
    entries.select_mode = ItemList.SELECT_TOGGLE
    entries.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    entries.custom_minimum_size.y = 105
    entries.tooltip_text = "Choose one technology per side. You can also add gold and resources."
    for row in options.technologies:
        var index := entries.add_item(str(row[1]))
        entries.set_item_metadata(index, int(row[0]))
    for row in options.resources:
        var index := entries.add_item("%s (%d turns)" % [str(row[1]), int(data.duration)])
        entries.set_item_metadata(index, -int(row[0]) - 1)
    column.add_child(menu.label("Technology and resources"))
    column.add_child(entries)
    if entries.item_count == 0:
        entries.hide()
        column.add_child(menu.label("None available"))
    entries.multi_selected.connect(func(index: int, selected: bool):
        if selected and int(entries.get_item_metadata(index)) >= 0:
            for other in entries.get_selected_items():
                if other != index and int(entries.get_item_metadata(other)) >= 0:
                    entries.deselect(other)
        queue_preview()
    )
    var selected: Label = menu.label("")
    column.add_child(selected)
    return {"gold": gold, "gold_per_turn": recurring, "goods": entries, "selected": selected}


func add_payment(column: VBoxContainer, field_name: String, caption: String, limit: int) -> SpinBox:
    var field := SpinBox.new()
    field.name = field_name
    field.max_value = limit
    field.editable = limit > 0
    column.add_child(menu.label(caption))
    column.add_child(field)
    field.value_changed.connect(queue_preview.unbind(1))
    return field


func fill(draft: Dictionary) -> void:
    peace.set_pressed_no_signal(draft.peace)
    passage.set_pressed_no_signal(draft.passage)
    for index in embargo.item_count:
        if int(embargo.get_item_metadata(index)) == int(draft.embargo):
            embargo.select(index)
    for key in sides:
        var side: Dictionary = sides[key]
        var terms: Dictionary = draft[key]
        for field in ["gold", "gold_per_turn"]:
            var payment: SpinBox = side[field]
            var amount := int(terms[field])
            payment.value = amount
            payment.get_line_edit().text = str(amount)
        var technologies := PackedInt64Array(terms.technologies)
        var resources := PackedInt64Array(terms.resources)
        var entries: ItemList = side.goods
        entries.deselect_all()
        for index in entries.item_count:
            var id := int(entries.get_item_metadata(index))
            if (id >= 0 and id in technologies) or (id < 0 and -id - 1 in resources):
                entries.select(index, false)


func draft_command(commit := false) -> String:
    var fields := PackedStringArray([
        "trade-counter" if data.incoming else "trade-propose",
        str(int(data.turn)), str(int(data.recipient)), str(int(peace.button_pressed)),
        str(int(passage.button_pressed)), str(int(embargo.get_item_metadata(embargo.selected))),
    ])
    for key in ["give", "receive"]:
        var side: Dictionary = sides[key]
        if commit:
            side.gold.apply()
            side.gold_per_turn.apply()
        var gold := int(side.gold.value)
        var recurring := int(side.gold_per_turn.value)
        var technologies := PackedStringArray()
        var resources := PackedStringArray()
        var selected := PackedStringArray()
        if gold > 0:
            selected.append("%d gold" % gold)
        if recurring > 0:
            selected.append("%d gold per turn" % recurring)
        var entries: ItemList = side.goods
        for index in entries.get_selected_items():
            var id := int(entries.get_item_metadata(index))
            if id < 0:
                resources.append(str(-id - 1))
            else:
                technologies.append(str(id))
            selected.append(entries.get_item_text(index))
        side.selected.text = "Selected: " + (", ".join(selected) if not selected.is_empty() else "None")
        fields.append_array(PackedStringArray([
            str(gold), str(recurring),
            ",".join(technologies) if not technologies.is_empty() else "-",
            ",".join(resources) if not resources.is_empty() else "-",
        ]))
    return " ".join(fields)


func queue_preview() -> void:
    if feedback != null:
        set_feedback("")
    if not preview_pending:
        preview_pending = true
        preview.call_deferred()


func set_feedback(message: String) -> void:
    feedback.text = message
    feedback.tooltip_text = message
    feedback.visible = not message.is_empty()


func preview() -> void:
    preview_pending = false
    if not is_inside_tree() or menu.is_queued_for_deletion():
        return
    var requires_peace: bool = data.at_war and not peace.button_pressed
    columns.visible = not requires_peace
    suggest.disabled = requires_peace
    submit.disabled = requires_peace
    if requires_peace:
        value.text = "Include a peace treaty to negotiate terms."
        return
    var command := draft_command()
    if data.incoming:
        submit.text = "Accept Offer" if command == initial_command else "Make Counteroffer"
    var quote: Dictionary = JSON.parse_string(interface.shell.game.quote_trade(command, false))
    if quote.has("error"):
        value.text = str(quote.error)
        return
    value.text = "Trade value\nYou offer %d gold · You request %d gold" % [
        int(quote.offered), int(quote.requested),
    ]


func suggest_terms() -> void:
    var result: Dictionary = JSON.parse_string(interface.shell.game.quote_trade(draft_command(true), true))
    if result.has("error"):
        set_feedback(str(result.error))
    else:
        fill(result.draft)
        preview()
        set_feedback("They would accept the terms shown.")


func propose() -> void:
    var command := draft_command(true)
    var result: String = interface.shell.game.command(command)
    if result.begins_with("Agreement accepted."):
        interface.show_trade_agreement(data)
    else:
        set_feedback(result.get_slice("\n", 0).trim_prefix("Native command error: "))


func cancel() -> void:
    if data.incoming:
        interface.finish_trade("decline")
    else:
        interface.shell.show_diplomacy()
