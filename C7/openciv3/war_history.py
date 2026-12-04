"""Remember losses separately for each opponent in Experimental AI."""
from dataclasses import replace
from typing import TYPE_CHECKING

from .diplomacy import WarMemory
from .units import Unit

if TYPE_CHECKING:
    from .game_state import GameState


def unit_strength(game: "GameState", unit: Unit) -> int:
    prototype = game.scenario.rules.units[unit.prototype]
    return max(prototype.attack, prototype.defense, prototype.bombard_strength)


def armed_strength(game: "GameState", owner: int) -> int:
    return sum(unit_strength(game, unit) for unit in game.units if unit.owner == owner)


def remember_war(game: "GameState", first: int, second: int, *, started: int | None = None) -> "GameState":
    diplomacy = game.diplomacy
    memories = diplomacy.war_memories
    initial_turn = game.turn if started is None else started
    for owner, rival in ((first, second), (second, first)):
        cities = sum(city.owner == owner for city in game.cities)
        memories[owner, rival] = WarMemory(initial_turn, cities, armed_strength(game, owner))
    diplomacy.war_memories = memories
    game.diplomacy = diplomacy
    return game


def remember_losses(game: "GameState", loser: int, rival: int, *, forces: int = 0, cities: int = 0) -> "GameState":
    diplomacy = game.diplomacy
    memories = diplomacy.war_memories
    memory = memories.get((loser, rival))
    # A town can be ceded as part of the peace signed earlier in this turn.
    if memory is not None and (memory.ended is None or memory.ended == game.turn):
        memories[loser, rival] = replace(memory, military_lost=memory.military_lost + forces,
                                         cities_lost=memory.cities_lost + cities)
        diplomacy.war_memories = memories
        game.diplomacy = diplomacy
    return game


def remember_peace(game: "GameState", first: int, second: int) -> "GameState":
    diplomacy = game.diplomacy
    memories = diplomacy.war_memories
    for owner, rival in ((first, second), (second, first)):
        memory = memories.get((owner, rival))
        if memory is not None and memory.ended is None:
            memories[owner, rival] = replace(memory, ended=game.turn)
    diplomacy.war_memories = memories
    game.diplomacy = diplomacy
    return game


def remember_tribute(game: "GameState", payer: int, rival: int, gold: int) -> "GameState":
    diplomacy = game.diplomacy
    memories = diplomacy.war_memories
    for owner, other, amount in ((payer, rival, gold), (rival, payer, -gold)):
        memory = memories.get((owner, other))
        if memory is not None and memory.ended == game.turn:
            memories[owner, other] = replace(memory, tribute_paid=amount)
    diplomacy.war_memories = memories
    game.diplomacy = diplomacy
    return game
