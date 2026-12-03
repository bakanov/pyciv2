extends SceneTree


func _initialize() -> void:
    run.call_deferred()


func run() -> void:
    change_scene_to_file("res://native/native_shell.tscn")
    await scene_changed
    var game: Node = current_scene.game
    game.start_campaign()
    var initial: String = game.debug_units()
    game.auto_play(1)
    var after_turn: String = game.debug_units()
    var expected := [
        "research=7 target=3 beakers=4 turns=1 science=10",
        "research=23 target=3 beakers=5 turns=1 science=10",
        "research=24 target=3 beakers=4 turns=1 science=10",
    ]
    if "research=7 target=None " not in initial or not expected.all(func(row): return row in after_turn):
        push_error("The AI research budget did not survive the first round.\n" + after_turn)
        quit(1)
        return
    game.auto_play(3)
    var after_discovery: String = game.debug_units()
    var next_projects := [
        "research=7 target=6 beakers=0 turns=0 science=10",
        "research=23 target=6 beakers=0 turns=0 science=10",
        "research=24 target=6 beakers=0 turns=0 science=10",
    ]
    if not next_projects.all(func(row): return row in after_discovery):
        push_error("AI research did not reset and start its next project on discovery.\n" + after_discovery)
        quit(1)
        return
    game.auto_play(5)
    var after_naval_move: String = game.debug_units()
    if "15 Galley owner=0 at=0,14" not in after_naval_move:
        push_error("The barbarian Galley did not find its coastal route.\n" + after_naval_move)
        quit(1)
        return
    game.auto_play(1)
    var after_human_discovery: String = game.debug_units()
    if "research=1 target=None beakers=0 turns=0 science=10" not in after_human_discovery:
        push_error("Human research did not reset after discovering Pottery.\n" + after_human_discovery)
        quit(1)
        return
    var expanded_visibility := [
        "visibility=1 known=46 visible=46 frontier=32",
        "visibility=7 known=46 visible=46 frontier=32",
        "visibility=23 known=45 visible=45 frontier=32",
        "visibility=24 known=45 visible=45 frontier=32",
    ]
    if not expanded_visibility.all(func(row): return row in after_human_discovery):
        push_error("Expanded city borders did not reveal the expected tiles.\n" + after_human_discovery)
        quit(1)
        return
    game.auto_play(3)
    var after_exploration: String = game.debug_units()
    if "18 Warrior owner=0 at=55,9" not in after_exploration \
            or "19 Horseman owner=0 at=54,16" not in after_exploration:
        push_error("Barbarian scouts did not follow separate exploration routes.\n" + after_exploration)
        quit(1)
        return
    game.auto_play(5)
    var after_settler: String = game.debug_units()
    if "27 Settler owner=1 at=54,52" not in after_settler \
            or "import_city=0 name=Rome owner=1 at=54,52 pop=1" not in after_settler \
            or "city=0 owner=1 shields=0 target=5" not in after_settler:
        push_error("Rome did not pay the population cost and queue an Archer.\n" + after_settler)
        quit(1)
        return
    game.auto_play(5)
    var escorted: String = game.debug_units()
    if "16 Archer owner=1 at=53,55" not in escorted or "27 Settler owner=1 at=53,55" not in escorted \
            or "goal=build_city destination=52,56 escort=16" not in escorted \
            or "escort=None escorting=27" not in escorted:
        push_error("The Settler and its escort did not keep their assignment while moving.\n" + escorted)
        quit(1)
        return
    game.auto_play(2)
    var founded: String = game.debug_units()
    if "import_city=4 name=Veii owner=1 at=52,56 pop=1" not in founded \
            or "27 Settler owner=1" in founded or "escorting=27" in founded:
        push_error("Founding Veii did not clear the escort assignment.\n" + founded)
        quit(1)
        return
    print("SHARED_CAMPAIGN_ECONOMY PASS")
    quit()
