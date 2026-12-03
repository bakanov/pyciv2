"""One Golden Age per civilization, triggered by combat or wonder production."""
from .building_rules import BuildingEffect, TRAIT_FLAGS
from .game_state import GameState


def start_golden_age(game: GameState, owner: int) -> bool:
    _, started = start_golden_age_state(game, owner)
    return started


def start_golden_age_state(game: GameState, owner: int) -> tuple[GameState, bool]:
    player = game.players[owner]
    rules = game.scenario.rules.global_rules
    duration = rules[0].golden_age_duration if rules else 0
    if game.game_over or player.barbarian or player.golden_age_turns is not None or duration <= 0:
        return game, False
    player.golden_age_turns = duration
    game.players[owner] = player
    return game, True


def start_wonder_golden_age(game: GameState, owner: int) -> bool:
    _, started = start_wonder_golden_age_state(game, owner)
    return started


def start_wonder_golden_age_state(game: GameState, owner: int) -> tuple[GameState, bool]:
    """Check the civilization's completed Great Wonders after a new one finishes."""
    if game.players[owner].golden_age_turns is not None:
        return game, False
    required = BuildingEffect(0)
    for trait_name in game.scenario.civilizations[owner].traits:
        required |= TRAIT_FLAGS.get(trait_name, BuildingEffect(0))
    if not required:
        return game, False

    matched = BuildingEffect(0)
    buildings = game.scenario.rules.buildings
    for city in game.cities:
        if city.owner != owner:
            continue
        for item in city.buildings:
            effects = buildings[item.building].effects
            if item.built_by == owner and effects & BuildingEffect.WONDER:
                matched |= effects & required
    if matched != required:
        return game, False
    return start_golden_age_state(game, owner)
