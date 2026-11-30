"""Manual resident assignments with ownership and exclusive-tile checks."""
from dataclasses import dataclass

from .cities import City, Resident
from .citizen_moods import recalculate_all_moods
from .game_state import GameState
from strategy.grid import within_rank


@dataclass(frozen=True)
class CitizenAssignment:
    citizen_type: int
    tile: tuple[int, int] | None


def _assignment_choices(game: GameState, city: City, resident: Resident) -> tuple[CitizenAssignment, ...]:
    player = game.players[city.owner]
    kinds = game.scenario.rules.citizens
    choices = [CitizenAssignment(index, None) for index, kind in enumerate(kinds)
               if not kind.default_citizen and (kind.prerequisite < 0 or kind.prerequisite in player.known_technologies)]
    default = next((index for index, kind in enumerate(kinds) if kind.default_citizen), None)
    if default is None:
        return tuple(choices)
    center = game.world.tile_at(city.x, city.y)
    if center is None:
        raise ValueError('City is outside the map')
    owners = {other.id: other.owner for other in game.cities}
    centers = {(other.x, other.y) for other in game.cities}
    occupied = {other.tile_worked for other_city in game.cities for other in other_city.residents if other is not resident}
    for tile in within_rank(game.world, center, game.scenario.rules.workable_rank):
        point = tile.x, tile.y
        if (point not in centers and point not in occupied
                and owners.get(game.ownership.get(point, -1)) == city.owner):
            choices.append(CitizenAssignment(default, point))
    return tuple(choices)


def assignments(game: GameState, city: City, resident: Resident) -> tuple[CitizenAssignment, ...]:
    if not any(other.id == city.id for other in game.cities) or not any(other is resident for other in city.residents):
        raise ValueError('City or resident no longer exists')
    return _assignment_choices(game, city, resident)


def assignments_at(game: GameState, city: City, resident_index: int) -> tuple[CitizenAssignment, ...]:
    if not any(other.id == city.id for other in game.cities) or not 0 <= resident_index < len(city.residents):
        raise ValueError('City or resident no longer exists')
    return _assignment_choices(game, city, city.residents[resident_index])


def assign_citizen_at_state(game: GameState, city: City, resident_index: int, choice: CitizenAssignment) -> City:
    if choice not in assignments_at(game, city, resident_index):
        raise ValueError('This resident assignment is no longer available')
    resident = city.residents[resident_index]
    resident.citizen_type = choice.citizen_type
    resident.tile_worked = choice.tile
    recalculate_all_moods(game)
    return city


def assign_citizen_state(game: GameState, city: City, resident: Resident, choice: CitizenAssignment) -> City:
    if choice not in assignments(game, city, resident):
        raise ValueError('This resident assignment is no longer available')
    resident.citizen_type = choice.citizen_type
    resident.tile_worked = choice.tile
    recalculate_all_moods(game)
    return city


def assign_citizen(game: GameState, city: City, resident: Resident, choice: CitizenAssignment) -> None:
    assign_citizen_state(game, city, resident, choice)
