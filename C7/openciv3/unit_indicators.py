"""Unit health, movement, and stack indicators in screen coordinates."""
from dataclasses import dataclass

from .game_state import GameState
from .unit_turns import max_hit_points
from .units import Unit

Rect = tuple[float, float, float, float]
RGB = tuple[int, int, int]


@dataclass(frozen=True)
class UnitIndicators:
    background: Rect | None
    health: tuple[Rect, ...]
    health_color: RGB
    fortified: Rect | None
    line_width: float
    movement: Rect | None
    movement_source: Rect | None
    stack: tuple[Rect, ...]


def indicators(game: GameState, unit: Unit, x: float, y: float, zoom: float,
               stack_size: int) -> UnitIndicators:
    if zoom <= 0:
        raise ValueError('Unit indicator zoom must be positive')
    kind = game.scenario.rules.units[unit.prototype]
    maximum = max_hit_points(game, unit)
    if maximum <= 0:
        raise ValueError('Unit maximum HP must be positive')
    # Legacy drawing compensates for zoom between 0.5 and 1; outside that
    # interval indicators scale with the map, while remaining anchored to units.
    pixel = zoom / min(1.0, max(0.5, zoom))
    fraction_height = (4 if maximum <= 6 else 2 if maximum <= 12 else 1) * pixel
    total = fraction_height * maximum + (maximum - 1) * pixel
    left = x - 26 * zoom
    top = y - 8 * zoom - total
    background: Rect | None = None
    fortified: Rect | None = None
    health: tuple[Rect, ...] = ()
    fraction = unit.hit_points / maximum
    color = (0,255,0) if fraction >= .67 else (255,255,0) if fraction >= .34 and maximum > 2 else (255,0,0)
    if kind.attack > 0 or kind.defense > 0:
        background = left, top, 2 * pixel, total
        health = tuple((left, top + total - fraction_height - (fraction_height + pixel) * index,
                        2 * pixel, fraction_height) for index in range(max(0, min(maximum, unit.hit_points))))
        if unit.fortified:
            fortified = left - pixel / 2, top - pixel / 2, 3 * pixel, total + pixel
    else:
        top = y - 26 * zoom
    hidden_stack = unit.owner != game.human_player and any(
        (city.x, city.y) == (unit.x, unit.y) for city in game.cities)
    movement: Rect | None = None
    movement_source: Rect | None = None
    if unit.owner == game.human_player:
        index = 4 if unit.movement_remaining <= 0 else 0 if unit.movement_remaining >= kind.movement else 2
        movement = left - 2 * pixel, top - 6 * pixel, 6 * pixel, 6 * pixel
        movement_source = 1 + 7 * index, 1, 6, 6
    stack = tuple((left - pixel, y - 8 * zoom + 3 * pixel * (index + 1), 4 * pixel, pixel)
                  for index in range(min(stack_size, 8))) if stack_size > 1 and not hidden_stack else ()
    return UnitIndicators(background, health, color, fortified, pixel, movement, movement_source, stack)
