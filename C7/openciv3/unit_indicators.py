"""Unit health, movement, and stack indicators in screen coordinates."""
from dataclasses import dataclass

from .game_state import GameState
from .naval_risk import movement_allowance
from .treasure import is_treasure
from .unit_entry import has_hidden_nationality
from .unit_turns import max_hit_points
from .units import Unit

Rect = tuple[float, float, float, float]
RGB = tuple[int, int, int]


def format_movement_points(points: float) -> str:
    points = max(0.0, points)
    nearest = round(points)
    tolerance = 0.005  # The C# display uses this tolerance for rounding.
    if abs(points - nearest) <= tolerance:
        return str(nearest)

    whole = int(points)
    remainder = points - whole
    # Use the smallest denominator within tolerance, including for custom road rates.
    for denominator in range(2, 101):
        numerator = round(remainder * denominator)
        if abs(remainder - numerator / denominator) <= tolerance:
            fraction = f'{numerator}/{denominator}'
            return f'({whole} {fraction})' if whole else f'({fraction})'
    return f'{points:g}'


def describe_stack_unit(game: GameState, unit: Unit) -> str:
    rules = game.scenario.rules
    prototype = rules.units[unit.prototype]
    attack = f'{prototype.attack}({prototype.bombard_strength})' if prototype.bombard_strength else str(prototype.attack)
    movement = str(movement_allowance(game, unit))
    own_unit = unit.owner == game.human_player
    if game.observer_mode or own_unit:
        movement = f'{format_movement_points(unit.movement_remaining)}/{movement}'
    name = unit.name
    if unit.nationality != unit.owner and (game.observer_mode or own_unit or not has_hidden_nationality(game, unit)):
        name = f'{game.scenario.civilizations[unit.nationality].adjective} {name}'
    if prototype.attack or prototype.defense:
        rank = rules.experience_levels[unit.experience].name
        name = f'{rank} {unit.hit_points}/{max_hit_points(game, unit)} {name}'
    return f'{name} ({attack}.{prototype.defense}.{movement})'


def selected_unit_status(game: GameState, unit: Unit) -> str:
    rules = game.scenario.rules
    kind = rules.units[unit.prototype]
    combatant = kind.attack > 0 or kind.defense > 0
    name = unit.name
    if unit.nationality != unit.owner:
        nationality = game.scenario.civilizations[unit.nationality].name
        name = f'{name} ({nationality})'
    if combatant:
        name = f'{rules.experience_levels[unit.experience].name} {name}'

    moves = format_movement_points(unit.movement_remaining)
    bomb = f'({kind.bombard_strength})' if kind.bombard_strength > 0 else ''
    stats = f'{kind.attack}{bomb}.{kind.defense}  ·  Moves {moves}/{movement_allowance(game, unit)}'
    if combatant:
        stats += f'\nHP {unit.hit_points}/{max_hit_points(game, unit)}'
    if any(other.transported_by == unit.id and is_treasure(game, other) for other in game.units):
        stats += ' · Carrying treasure' if combatant else '\nCarrying treasure'

    city = next((city for city in game.cities if city.owner == unit.owner
                 and (city.x, city.y) == (unit.x, unit.y)), None)
    location = ''
    if city is not None:
        location = city.name
    else:
        tile = game.world.tile_at(unit.x, unit.y)
        if tile is not None:
            location = rules.terrains[tile.overlay_terrain].name
    return f'{name}\n{stats}\n{location}'.rstrip()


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
        maximum_moves = movement_allowance(game, unit)
        index = 4 if unit.movement_remaining <= 0 else 0 if unit.movement_remaining >= maximum_moves else 2
        movement = left - 2 * pixel, top - 6 * pixel, 6 * pixel, 6 * pixel
        movement_source = 1 + 7 * index, 1, 6, 6
    stack = tuple((left - pixel, y - 8 * zoom + 3 * pixel * (index + 1), 4 * pixel, pixel)
                  for index in range(min(stack_size, 8))) if stack_size > 1 and not hidden_stack else ()
    return UnitIndicators(background, health, color, fortified, pixel, movement, movement_source, stack)
