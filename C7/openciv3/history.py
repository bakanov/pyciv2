"""Per-player turn scores and historical records used by game reports."""
from dataclasses import dataclass
from math import floor
from struct import pack, unpack
from typing import TYPE_CHECKING

from .cities import CitizenMood

if TYPE_CHECKING:
    from .game_state import GameState


@dataclass(frozen=True)
class HistoryRecord:
    date: int
    power: int
    score: int
    culture: int
    victory_points: int = 0


def turn_score(game: 'GameState', owner: int) -> int:
    cities = [city for city in game.cities if city.owner == owner]
    city_ids = {city.id for city in cities}
    knowledge = game.visibility[owner]
    territory = sum((tile.x, tile.y) in knowledge.known
                    and game.ownership.get((tile.x, tile.y)) in city_ids
                    and tile.base_terrain != 13 for tile in game.world.tiles)
    population = 0
    for city in cities:
        for resident in city.residents:
            if not game.scenario.rules.citizens[resident.citizen_type].default_citizen:
                population += 1
            elif resident.mood == CitizenMood.HAPPY:
                population += 2
            elif resident.mood == CitizenMood.CONTENT:
                population += 1
    # Legacy uses difficulty's index rather than the unused BIQ score multiplier.
    return (territory + population) * (game.difficulty + 1)


def _single(value: float) -> float:
    return float(unpack('<f', pack('<f', value))[0])


def record_player_history_state(game: 'GameState', owner: int) -> tuple['GameState', HistoryRecord | None]:
    """Append the player’s score after city updates. Power retains its legacy placeholder."""
    if game.game_over or owner not in game.history:
        return game, None
    records = game.history[owner]
    last = records[-1] if records else None
    previous = last.score if last is not None else 0
    # Preserve the legacy cumulative average's per-turn flooring and float32 math.
    delta = _single(_single(_single(float(turn_score(game, owner))) - _single(float(previous))) / _single(float(len(records) + 1)))
    score = floor(_single(_single(float(previous)) + delta))
    record = HistoryRecord(game.scenario.options.calendar.raw(game.turn),
        last.power if last is not None else 100, score,
        sum(city.culture.get(owner, 0) for city in game.cities if city.owner == owner),
        game.players[owner].victory_points)
    records.append(record)
    game.history[owner] = records
    return game, record


def record_player_history(game: 'GameState', owner: int) -> HistoryRecord | None:
    _, record = record_player_history_state(game, owner)
    return record
