"""City atlas selection and map placement, independent of Godot."""
from collections.abc import Set
from dataclasses import dataclass

from .building_effects import effective_buildings
from .game_state import GameState
from .map_view import MapCamera


@dataclass(frozen=True)
class CityGraphics:
    size_rank: int
    era: int
    walls: bool


def city_graphics(size: int, era: int, town_limit: int, city_limit: int, walls: bool) -> CityGraphics:
    if size < 0 or era < 0:
        raise ValueError('Invalid city population or era')
    rank = int(size > town_limit) + int(size > city_limit)
    return CityGraphics(rank, era, walls and rank == 0)


@dataclass(frozen=True)
class CityDraw:
    city: int
    graphics: CityGraphics
    x: float
    y: float


def city_draws(game: GameState, camera: MapCamera, *, observer: bool = False,
               covered: Set[tuple[int, int]] = frozenset()) -> list[CityDraw]:
    cities = {(city.x, city.y): city for city in game.cities if city.size > 0}
    known = game.visibility[game.human_player].known
    rules = game.scenario.rules
    limits = rules.global_rules[0]
    graphics: dict[int, CityGraphics] = {}
    result = []
    for tile, x, y in camera.visible_tiles(game.world):
        point = (tile.x, tile.y)
        city = cities.get(point)
        if city is None or (not observer and point not in known) or (x, y) in covered:
            continue
        if city.id not in graphics:
            walls = city.walls or any(rules.buildings[item.building].is_wall
                for item in effective_buildings(city, game.cities, game.players, game.world, rules))
            graphics[city.id] = city_graphics(city.size, game.players[city.owner].era,
                limits.maximum_level1_city_size, limits.maximum_level2_city_size, walls)
        sx, sy = camera.screen_position(x, y)
        result.append(CityDraw(city.id, graphics[city.id], sx - 83 * camera.zoom, sy - 47.5 * camera.zoom))
    return result
