"""One Golden Age per civilization, triggered by combat or wonder production."""
from .building_rules import BuildingEffect, TRAIT_FLAGS
from .game_state import GameState


def start_golden_age(game: GameState, owner: int) -> bool:
    player = game.players[owner]
    rules = game.scenario.rules.global_rules
    duration = rules[0].golden_age_duration if rules else 0
    if game.game_over or player.barbarian or player.golden_age_turns is not None or duration <= 0:
        return False
    player.golden_age_turns = duration
    return True


def start_wonder_golden_age(game: GameState, owner: int) -> bool:
    """Check the civilization's completed Great Wonders after a new one finishes."""
    if game.players[owner].golden_age_turns is not None:
        return False
    required = BuildingEffect(0)
    for trait in game.scenario.civilizations[owner].traits:
        required |= TRAIT_FLAGS.get(trait, BuildingEffect(0))
    if not required:
        return False

    matched = BuildingEffect(0)
    buildings = game.scenario.rules.buildings
    for city in game.cities:
        if city.owner != owner:
            continue
        for item in city.buildings:
            effects = buildings[item.building].effects
            if item.built_by == owner and effects & BuildingEffect.WONDER:
                matched |= effects & required
    return matched == required and start_golden_age(game, owner)
