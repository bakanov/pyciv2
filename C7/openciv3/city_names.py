"""Civilization city-name selection shared by human and automated founding."""
from .game_state import GameState


def next_city_name(game: GameState, owner: int) -> str:
    names = game.scenario.civilizations[owner].city_names
    if not names:
        raise ValueError('Civilization has no city names')
    used = {city.name for city in game.cities if city.owner == owner}
    cycle = 0
    while True:
        for name in names:
            candidate = ('New ' if cycle % 2 else '') + name + (f' {cycle // 2 + 1}' if cycle >= 2 else '')
            if candidate not in used:
                return candidate
        cycle += 1
