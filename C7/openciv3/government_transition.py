"""Government eligibility and legacy anarchy duration, without UI state."""
from random import Random
from .corruption import adjusted_optimal_cities
from .game_state import GameState


def available_governments(game: GameState, owner: int) -> tuple[int, ...]:
    known = game.players[owner].known_technologies
    return tuple(index for index, government in enumerate(game.scenario.rules.governments)
                 if not government.transition_type
                 and (government.prerequisite < 0 or government.prerequisite in known))


def anarchy_duration(game: GameState, owner: int, *, rng: Random) -> int:
    player = game.players[owner]
    if 'Religious' in game.scenario.civilizations[owner].traits:
        return 2
    transition = next((index for index, government in enumerate(game.scenario.rules.governments)
                       if government.transition_type), None)
    if transition is None:
        raise ValueError('Rules do not define a transition government')
    # Legacy switches government before calculating its adjusted city limit.
    optimum = adjusted_optimal_cities(game, owner, government=transition)
    cities = sum(city.owner == owner for city in game.cities)
    if optimum <= 0:
        raise ValueError('Anarchy requires a positive adjusted city limit')
    random_part = 2 + rng.randrange(3) + rng.randrange(3)
    result = random_part + int(min(3, 3 * cities / optimum))
    limit = game.scenario.difficulties[game.difficulty].max_ai_anarchy_turns
    return min(result, limit) if not game.is_human_controlled(player) and limit > 0 else result


def start_revolution_state(game: GameState, owner: int, *, rng: Random) -> tuple[GameState, int]:
    from .citizen_moods import recalculate_all_moods_state
    player = game.players[owner]
    if not player.included or player.defeated:
        raise ValueError('Revolution requires an active civilization')
    if game.scenario.rules.governments[player.government].transition_type:
        raise ValueError('A revolution is already underway')
    if not any(index != player.government for index in available_governments(game, owner)):
        raise ValueError('No alternative government is available')
    transition = next((index for index, government in enumerate(game.scenario.rules.governments)
                       if government.transition_type), None)
    if transition is None:
        raise ValueError('Rules do not define a transition government')
    duration = anarchy_duration(game, owner, rng=rng)
    player.government = transition
    player.anarchy_until = game.turn + duration
    players = game.players
    players[owner] = player
    game.players = players
    game = recalculate_all_moods_state(game)
    return game, duration


def start_revolution(game: GameState, owner: int, *, rng: Random) -> int:
    _, duration = start_revolution_state(game, owner, rng=rng)
    return duration


def select_government_state(game: GameState, owner: int, government: int) -> GameState:
    from .citizen_moods import recalculate_all_moods_state
    player = game.players[owner]
    if not player.included or player.defeated:
        raise ValueError('Government selection requires an active civilization')
    if not game.scenario.rules.governments[player.government].transition_type:
        raise ValueError('Start a revolution before changing government')
    if game.turn < player.anarchy_until:
        raise ValueError('The revolution has not finished')
    if government not in available_governments(game, owner):
        raise ValueError('Government is not available')
    player.government = government
    player.anarchy_until = 0
    players = game.players
    players[owner] = player
    game.players = players
    return recalculate_all_moods_state(game)


def select_government(game: GameState, owner: int, government: int) -> None:
    select_government_state(game, owner, government)
