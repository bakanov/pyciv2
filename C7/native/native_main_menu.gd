extends Node

const MENU_FRAME = preload("res://native/menu_frame.gd")

var shell: Node
var scenario_dialog: FileDialog
var media_dialog: FileDialog
var scenario_setup: Control


func _ready() -> void:
    var installed: bool = not shell.classic_media_directory.is_empty()
    for name in ["NewGame", "QuickStart", "Autopilot", "LoadGame", "LoadScenario"]:
        get_node("%MainMenuContainer/" + name).visible = installed
    var coast_path := OS.get_environment("OPENCIV3_MERCHANT_COAST")
    if coast_path.is_empty():
        var config_root := OS.get_environment("OPENCIV3_CONFIG_ROOT")
        var root := OS.get_executable_path().get_base_dir() if config_root.is_empty() else config_root.get_base_dir()
        coast_path = root.path_join("scenarios/Merchant-Coast.c7py")
    if installed and FileAccess.file_exists(coast_path):
        var items: VBoxContainer = %MainMenuContainer
        var coast := Button.new()
        coast.name = "MerchantCoast"
        coast.text = "Play Merchant Coast"
        coast.tooltip_text = "A ready-to-play Roman harbor with three trading partners"
        coast.alignment = HORIZONTAL_ALIGNMENT_LEFT
        coast.custom_minimum_size = Vector2(200, 36)
        items.add_child(coast)
        items.move_child(coast, 0)
        items.add_theme_constant_override("separation", 8)
        coast.pressed.connect(start_merchant_coast.bind(coast_path))
    %MissingMedia.visible = not installed
    media_dialog = file_dialog("Locate Civilization III Files", [])
    media_dialog.file_mode = FileDialog.FILE_MODE_OPEN_DIR
    media_dialog.dir_selected.connect(select_media)
    scenario_dialog = file_dialog("Load Scenario", ["*.biq ; Civilization III scenarios"])
    if installed:
        var directory: String = shell.classic_media_directory.path_join("Conquests/Scenarios")
        scenario_dialog.current_dir = directory if DirAccess.dir_exists_absolute(directory) else shell.classic_media_directory
    scenario_dialog.file_selected.connect(func(path: String):
        scenario_dialog.hide()
        var error: String = shell.start_scenario(path)
        if not error.is_empty():
            show_error("Could not open scenario", error)
    )


func locate_media() -> void:
    if not shell.classic_media_directory.is_empty():
        media_dialog.current_dir = shell.classic_media_directory
    media_dialog.popup_centered_clamped(Vector2i(700, 500))


func select_media(directory: String) -> void:
    media_dialog.hide()
    var error: String = shell.remember_classic_media(directory)
    if error.is_empty():
        get_tree().reload_current_scene.call_deferred()
    else:
        show_error("Could not use this installation", error)


func file_dialog(title: String, formats: PackedStringArray) -> FileDialog:
    var dialog := FileDialog.new()
    dialog.title = title
    dialog.file_mode = FileDialog.FILE_MODE_OPEN_FILE
    dialog.access = FileDialog.ACCESS_FILESYSTEM
    dialog.filters = formats
    dialog.transient = true
    dialog.exclusive = true
    add_child(dialog)
    return dialog


func start_merchant_coast(path: String) -> void:
    if not shell.enable_python_gameplay():
        return
    var interface: Control = shell.native_interface
    var error: String = shell.open_campaign(path)
    if not error.is_empty():
        show_error("Could not open Merchant Coast", error)
        return
    var frame: CenterContainer = interface.menu_frame("Merchant Coast", 550.0)
    frame.body.add_child(frame.label("Ostia, 500 BC", 20))
    frame.body.add_child(frame.label("Your nation holds the merchant charter on the strait. Your account at Ostia starts empty. Sell surplus Wines to fund it."))
    frame.body.add_child(frame.label("Compare the delivered prices for Chinese iron and a premium import. Food from the northern farms can grow Ostia this harvest. Puteoli, your second harbor, is building a competing market."))
    frame.body.add_child(frame.label("The market catalogue updates after a sale. Gold earned at one market stays there. The Credit desk, Ledger and My markets remain available from the desk menu."))
    frame.action(frame.footer, "Explore the map", interface.hide)
    var desk: Button = frame.action(frame.footer, "Open Harbor Exchange", interface.show_harbor_exchange.bind(-1, "shop", "map"))
    desk.grab_focus()


func new_game() -> void:
    open_world_setup(false)


func quick_start() -> void:
    open_world_setup(true)


func start_autopilot() -> void:
    if not shell.experimental_ai:
        shell.enable_experimental_ai()
    if shell.experimental_ai:
        open_world_setup(true, true)


func open_world_setup(quick: bool, autopilot := false) -> void:
    if has_node("WorldSetup"):
        return
    var options: Variant = JSON.parse_string(shell.game.new_world_options())
    if not options is Array or options[0].is_empty() or options[1].is_empty() or options[2].is_empty():
        var message := str(options.get("error", "Could not read world options")) if options is Dictionary else "No world options"
        show_error("Could not start game", message)
        return
    var setup := preload("res://native/world_setup.gd").new()
    setup.name = "WorldSetup"
    setup.shell = shell
    setup.options = options
    setup.quick_start = quick
    setup.autopilot = autopilot
    add_child(setup)


func open_saves() -> void:
    shell.open_load_dialog()


func open_scenarios() -> void:
    scenario_dialog.popup_centered_clamped(Vector2i(700, 500))


func show_error(title: String, message: String) -> void:
    var dialog := AcceptDialog.new()
    dialog.title = title
    dialog.dialog_text = message
    dialog.dialog_autowrap = true
    dialog.min_size = Vector2i(360, 120)
    add_child(dialog)
    dialog.confirmed.connect(dialog.queue_free)
    dialog.canceled.connect(dialog.queue_free)
    dialog.popup_centered()


func show_scenario_options(path: String) -> void:
    if is_instance_valid(scenario_setup):
        return
    var response: String
    if shell.game.has_method("prepare_scenario"):
        response = shell.game.prepare_scenario(path)
    else:
        response = shell.game.reference_biq_options(path)
    var data: Variant = JSON.parse_string(response)
    if not data is Dictionary or data.has("error"):
        var error := str(data.get("error", "Could not read the scenario")) if data is Dictionary else "Could not read the scenario"
        show_error("Could not open scenario", error)
        return
    if data.civilizations.is_empty() or data.difficulties.is_empty():
        shell.game.discard_prepared_scenario()
        show_error("Could not open scenario", "The scenario needs a playable civilization and a difficulty level.")
        return
    show_setup(path.get_file().get_basename(), data)


func show_setup(title: String, data: Dictionary) -> void:
    scenario_setup = Control.new()
    scenario_setup.name = "ScenarioSetup"
    add_child(scenario_setup)
    scenario_setup.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    %MainMenuContainer.hide()
    var shade := ColorRect.new()
    shade.color = Color(0.06, 0.05, 0.03, 0.75)
    scenario_setup.add_child(shade)
    shade.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    var frame := MENU_FRAME.new()
    scenario_setup.add_child(frame)
    frame.build(title, 460.0)

    var civilization := setup_field(frame, "Civilization", data.civilizations, "Rome")
    var profile := HBoxContainer.new()
    profile.add_theme_constant_override("separation", 14)
    frame.body.add_child(profile)
    var portrait := TextureRect.new()
    portrait.name = "ScenarioPortrait"
    portrait.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
    portrait.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
    portrait.custom_minimum_size = Vector2(115, 115)
    profile.add_child(portrait)
    var identity := frame.label("", 17)
    identity.name = "ScenarioLeader"
    identity.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
    identity.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    profile.add_child(identity)
    civilization.item_selected.connect(show_profile.bind(data.profiles, portrait, identity))
    show_profile(civilization.selected, data.profiles, portrait, identity)
    var difficulty := setup_field(frame, "Difficulty", data.difficulties, "Regent")
    var error: Label = frame.label("")
    error.hide()
    frame.body.add_child(error)
    var cancel: Button = frame.action(frame.footer, "Cancel", close_scenario_setup)
    cancel.name = "CancelScenario"
    var escape := InputEventAction.new()
    escape.action = &"ui_cancel"
    cancel.shortcut = Shortcut.new()
    cancel.shortcut.events = [escape]
    var start: Button = frame.action(frame.footer, "Start Scenario", func():
        var result: String = shell.game.start_reference_biq(
            civilization.get_item_text(civilization.selected), difficulty.get_item_text(difficulty.selected))
        var failure: String = shell.finish_scenario_start(result)
        if not failure.is_empty():
            error.text = failure
            error.show()
    )
    start.name = "StartScenario"
    start.grab_focus.call_deferred()


func close_scenario_setup() -> void:
    shell.game.discard_prepared_scenario()
    remove_child(scenario_setup)
    scenario_setup.queue_free()
    scenario_setup = null
    %MainMenuContainer.show()
    %MainMenuContainer.get_node("LoadScenario").grab_focus.call_deferred()


func show_profile(index: int, choices: Array, portrait: TextureRect, identity: Label) -> void:
    var profile: Dictionary = choices[index]
    identity.text = "%s of the %s" % [profile.leader, profile.noun]
    if not profile.traits.is_empty():
        identity.text += "\n" + ", ".join(PackedStringArray(profile.traits))
    var path: String = profile.portrait
    portrait.texture = null if path.is_empty() else shell.hud_atlas.load_classic(path, Rect2(0, 115, 115, 115), false, false)
    portrait.visible = portrait.texture != null


func setup_field(frame: CenterContainer, title: String, choices: Array, preferred: String) -> OptionButton:
    var row := HBoxContainer.new()
    var label: Label = frame.label(title)
    label.custom_minimum_size.x = 115.0
    row.add_child(label)
    var options := OptionButton.new()
    options.name = title
    options.size_flags_horizontal = Control.SIZE_EXPAND_FILL
    options.fit_to_longest_item = false
    options.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
    frame.style_button(options)
    for choice in choices:
        options.add_item(choice)
        if choice == preferred:
            options.select(options.item_count - 1)
    row.add_child(options)
    frame.body.add_child(row)
    return options


func preferences() -> void:
    shell.show_preferences(self)


func credits() -> void:
    if has_node("CreditsScreen"):
        return
    var screen := preload("res://native/credits_screen.tscn").instantiate()
    if not shell.classic_media_directory.is_empty():
        screen.background = shell.hud_atlas.load_classic("Art/Credits/credits_background.pcx", Rect2(), false, false)
    screen.closed.connect(func():
        $Control.show()
        %MainMenuContainer.get_node("Credits").grab_focus()
    )
    $Control.hide()
    add_child(screen)


func quit_game() -> void:
    shell.quit_game()
