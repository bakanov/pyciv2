extends RefCounted


func show_workers(interface: Control, report: Dictionary) -> void:
    var menu: CenterContainer = interface.menu_frame("Worker Orders", 390.0)
    if report.get("working", false):
        var stop: Button = menu.action(menu.body, "Stop Work", interface.request_unit_order.bind("stop", -1))
        stop.name = "StopWorkOption"
    elif report.get("orders", []).is_empty():
        menu.body.add_child(menu.label("This worker has no available jobs on this tile."))
    else:
        for job in report.orders:
            var caption: String = interface.shell.worker_job_caption(job)
            var button: Button = menu.action(menu.body, caption, interface.request_unit_order.bind("work", int(job[0])))
            button.name = "WorkerJob_%d" % int(job[0])
            button.tooltip_text = caption
            button.icon = interface.shell.worker_order_texture(str(job[4]))
            button.add_theme_constant_override("icon_max_width", 26)
    escape_closes(menu.action(menu.footer, "Close", interface.hide))


func show_special_orders(interface: Control, report: Dictionary) -> void:
    var menu: CenterContainer = interface.menu_frame("Unit Actions", 390.0)
    if report.get("orders", []).is_empty():
        menu.body.add_child(menu.label("The selected unit has no special orders here."))
    for order in report.get("orders", []):
        var row := VBoxContainer.new()
        row.add_theme_constant_override("separation", 3)
        menu.body.add_child(row)
        var button: Button = menu.action(row, order.label, interface.submit_special_order.bind(order.action, order))
        button.name = str(order.action).capitalize() + "Order"
        button.disabled = not order.enabled
        if order.has("icon"):
            button.icon = interface.unit_stack_texture(int(order.icon))
            button.add_theme_constant_override("icon_max_width", 26)
        if not str(order.detail).is_empty():
            row.add_child(menu.label(order.detail, 13))
    escape_closes(menu.action(menu.footer, "Close", interface.hide))


func show_confirmation(interface: Control, action: String, job: int, quote: Dictionary, point: Vector2i) -> void:
    var village := action == "found" and bool(quote.get("is_village", false))
    var caption: String = {
        "found": "Found Village" if village else "Found City",
        "disband": "Disband Unit", "work": "Replace Improvement", "stop": "Stop Work",
    }[action]
    var menu: CenterContainer = interface.menu_frame(caption, 408.0)
    var name_input: LineEdit
    match action:
        "found":
            if village:
                menu.body.add_child(menu.label("Villages produce Wealth and grow to %d residents." % int(quote.population_limit)))
            menu.body.add_child(menu.label("Village name" if village else "City name"))
            name_input = LineEdit.new()
            name_input.name = "FoundCityName"
            name_input.text = quote.suggested_name
            menu.body.add_child(name_input)
        "disband":
            var details := "Disband %s?" % quote.unit
            if int(quote.shields) > 0:
                details += "\nThe city receives %d shields." % int(quote.shields)
            if int(quote.cargo) > 0:
                details += "\nUnits aboard that will also be lost: %d." % int(quote.cargo)
            if quote.eliminates:
                details += "\nThis will eliminate your civilization."
            menu.body.add_child(menu.label(details))
        "work":
            menu.body.add_child(menu.label("%s will replace the existing %s. Start work?" %
                [quote.name, ", ".join(PackedStringArray(quote.replaced))]))
        "stop":
            var duration := "No progress possible" if quote.turns == null else "%d turns remaining" % int(quote.turns)
            menu.body.add_child(menu.label("Stop %s? Its accumulated work will be lost.\n%s." % [quote.name, duration]))
    var feedback: Label = menu.label("")
    feedback.name = "UnitOrderFeedback"
    feedback.hide()
    menu.body.add_child(feedback)
    var submit := func():
        var value := name_input.text.strip_edges() if is_instance_valid(name_input) else ""
        if action == "found" and value.is_empty():
            feedback.text = "Enter a village name." if village else "Enter a city name."
            feedback.show()
            return
        var error: String = interface.shell.submit_unit_order(action, job, quote, point, value)
        if not error.is_empty():
            feedback.text = error
            feedback.show()
    var confirm: Button = menu.action(menu.footer, "Confirm", submit)
    confirm.name = "ConfirmUnitOrder"
    var cancel: Button = menu.action(menu.footer, "Cancel", interface.hide)
    cancel.name = "CancelUnitOrder"
    escape_closes(cancel)
    if is_instance_valid(name_input):
        name_input.text_submitted.connect(func(_value: String): submit.call())
        name_input.grab_focus()
        name_input.select_all()


func escape_closes(button: Button) -> void:
    var escape := InputEventAction.new()
    escape.action = &"ui_cancel"
    button.shortcut = Shortcut.new()
    button.shortcut.events = [escape]
