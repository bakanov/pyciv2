extends RefCounted

const REPORTS := {
    "wonders": ["Wonders of the World", "wonders_background"],
    "demographics": ["Demographics", "demographics"],
    "trade": ["Trade Advisor", "trade"],
    "military": ["Military Advisor", "military"],
    "foreign": ["Foreign Advisor", "foreign"],
    "culture": ["Cultural Advisor", "culture"],
}


func show_report(interface: Control, page: String, tab: String, data: Dictionary) -> void:
    var definition: Array = REPORTS[page]
    var menu: CenterContainer = interface.menu_frame(definition[0], 780.0)
    var path := "Art/Advisors/%s.pcx" % definition[1]
    if page == "demographics":
        show_demographics(interface, menu, path, data.sections)
    else:
        var artwork := report_texture(interface, path, Rect2())
        menu.use_classic_frame(artwork, Vector2(30, 34))
        if page != "wonders":
            var crop := Rect2(1, (int(data.era) + 1) * 150 - 110, 149, 110)
            var portrait := report_texture(interface, "Art/SmallHeads/popup%s.pcx" % page.to_upper(), crop)
            interface.add_menu_portrait(menu, portrait, "ReportAdvisorPortrait", 110.0)
        if page == "foreign":
            var tabs := HBoxContainer.new()
            menu.body.add_child(tabs)
            for other in ["treaties", "trades", "details"]:
                var button: Button = menu.action(tabs, other.capitalize(),
                    interface.shell.show_civilization_report.bind(page, other))
                button.disabled = other == tab
            menu.action(menu.footer, "Diplomacy", interface.shell.show_diplomacy.bind(""))
        for section in data.sections:
            add_section(interface, menu, menu.body, page, section)
        if data.rows.is_empty():
            var empty: String = {
                "foreign": "No active trade agreements." if tab == "trades" else "No civilizations met.",
                "trade": "No known strategic resources or luxuries.",
                "military": "No units.",
                "culture": "No cities.",
            }.get(page, "")
            if not empty.is_empty():
                menu.body.add_child(menu.label(empty))
        else:
            add_rows(interface, menu, menu.body, page, data.rows)
    var close: Button = menu.action(menu.footer, "Close", interface.hide)
    var escape := InputEventAction.new()
    escape.action = &"ui_cancel"
    close.shortcut = Shortcut.new()
    close.shortcut.events = [escape]


func show_demographics(interface: Control, menu: CenterContainer, path: String, sections: Array) -> void:
    var columns := HBoxContainer.new()
    columns.add_theme_constant_override("separation", 12)
    menu.body.add_child(columns)
    var regions := [Rect2(48, 84, 464, 629), Rect2(529, 84, 452, 629)]
    var names := ["LargestCities", "CivilizationTotals"]
    for index in sections.size():
        var panel := PanelContainer.new()
        panel.name = names[index]
        panel.size_flags_horizontal = Control.SIZE_EXPAND_FILL
        var artwork := report_texture(interface, path, regions[index])
        if artwork != null:
            var background := StyleBoxTexture.new()
            background.texture = artwork
            background.set_content_margin_all(12)
            panel.add_theme_stylebox_override("panel", background)
        columns.add_child(panel)
        var body := VBoxContainer.new()
        panel.add_child(body)
        add_section(interface, menu, body, "demographics", sections[index])


func add_section(interface: Control, menu: CenterContainer, parent: VBoxContainer, page: String, section: Array) -> void:
    parent.add_child(menu.label(str(section[0]), 18))
    add_rows(interface, menu, parent, page, section[1])


func add_rows(interface: Control, menu: CenterContainer, parent: VBoxContainer, page: String, rows: Array) -> void:
    for row in rows:
        var line := HBoxContainer.new()
        line.add_theme_constant_override("separation", 9)
        parent.add_child(line)
        var index := int(row[2])
        if index >= 0:
            var resource := page == "trade"
            var path := "Art/resources.pcx" if resource else "Art/Units/units_32.pcx"
            var crop := Rect2(index % 6 * 50, index / 6 * 50, 50, 50) if resource else (
                Rect2(1 + index % 14 * 33, 1 + index / 14 * 33, 32, 32))
            var icon := TextureRect.new()
            icon.name = "ReportIcon"
            icon.texture = report_texture(interface, path, crop, not resource)
            icon.custom_minimum_size = Vector2(26, 26)
            icon.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
            icon.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
            line.add_child(icon)
        var label: Label = menu.label(str(row[0]))
        label.size_flags_horizontal = Control.SIZE_EXPAND_FILL
        line.add_child(label)
        var detail := str(row[1])
        if not detail.is_empty():
            var value: Label = menu.label(detail)
            value.size_flags_horizontal = Control.SIZE_EXPAND_FILL
            line.add_child(value)


func report_texture(interface: Control, path: String, crop: Rect2, shadows := false) -> Texture2D:
    var resolved: String = interface.shell.game.resolve_campaign_asset(path)
    return interface.atlas.load_classic(path if resolved.is_empty() else resolved, crop, shadows, false)
