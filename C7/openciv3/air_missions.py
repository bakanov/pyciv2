"""Aircraft basing and relocation on the Conquests map."""
from dataclasses import dataclass

from .game_state import GameState
from strategy.grid_geometry import distance
from .pathfinding import EPSILON
from .unit_entry import border_closed, can_carry, free_capacity, transported_units
from .unit_missions import clear_unit_missions_state
from .unit_movement import store_moved_unit
from .unit_rules import UnitDomain, UnitOrder
from .units import Unit
from .visibility import update_visibility
from .world import Overlay, Tile


@dataclass(frozen=True)
class AirBase:
    name: str
    carrier: int | None = None


def can_rebase(game: GameState, unit: Unit) -> bool:
    kind = game.scenario.rules.units[unit.prototype]
    return (kind.domain == UnitDomain.AIR and bool(kind.orders & UnitOrder.REBASE)
            and kind.operational_range > 0 and unit.movement_remaining > EPSILON)


def rebase_destination(game: GameState, unit: Unit, tile: Tile) -> AirBase | None:
    point = (tile.x, tile.y)
    origin = game.world.tile_at(unit.x, unit.y)
    if origin is None or point == (unit.x, unit.y) or not can_rebase(game, unit):
        return None
    kind = game.scenario.rules.units[unit.prototype]
    if distance(game.world, origin, tile) > 3 * kind.operational_range or border_closed(game, unit.owner, point):
        return None
    city = next((city for city in game.cities if (city.x, city.y) == point), None)
    if city is not None:
        return AirBase(city.name) if city.owner == unit.owner else None
    if point not in game.visibility[unit.owner].visible:
        return None
    occupants = [other for other in game.units if (other.x, other.y) == point and other.hit_points > 0]
    if any(other.owner != unit.owner for other in occupants):
        return None
    claim = game.ownership.get(point)
    territory = next((city.owner for city in game.cities if city.id == claim), None)
    field_owner = tile.installation_owner if tile.installation_owner is not None else territory
    if tile.overlays & Overlay.AIRFIELD and field_owner == unit.owner and territory in (None, unit.owner):
        return AirBase('airfield')
    if any(other.transported_by == unit.id for other in game.units):
        return None
    for carrier in sorted(occupants, key=lambda other: other.id):
        carrier_kind = game.scenario.rules.units[carrier.prototype]
        if (carrier.transported_by is None and can_carry(carrier_kind, kind)
                and carrier_kind.orders & UnitOrder.UNLOAD and free_capacity(game, carrier) > 0):
            return AirBase(carrier.name, carrier.id)
    return None


def rebase_options(game: GameState, unit: Unit) -> list[tuple[Tile, AirBase]]:
    """Find legal city, airfield, and carrier destinations for an aircraft."""
    if not can_rebase(game, unit):
        return []
    kinds = game.scenario.rules.units
    kind = kinds[unit.prototype]
    points = {(city.x, city.y) for city in game.cities if city.owner == unit.owner}
    points.update((other.x, other.y) for other in game.units
                  if other.owner == unit.owner and kinds[other.prototype].capacity > 0
                  and can_carry(kinds[other.prototype], kind))
    for point in game.visibility[unit.owner].visible:
        tile = game.world.tile_at(*point)
        if tile is not None and tile.overlays & Overlay.AIRFIELD:
            points.add(point)
    options: list[tuple[Tile, AirBase]] = []
    for point in sorted(points, key=lambda point: (point[1], point[0])):
        tile = game.world.tile_at(*point)
        if tile is not None and (base := rebase_destination(game, unit, tile)) is not None:
            options.append((tile, base))
    return options


def rebase_aircraft(game: GameState, unit: Unit, tile: Tile) -> AirBase:
    _, base = rebase_aircraft_state(game, unit, tile)
    return base


def rebase_aircraft_state(game: GameState, unit: Unit, tile: Tile) -> tuple[GameState, AirBase]:
    base = rebase_destination(game, unit, tile)
    if base is None:
        raise ValueError('Choose a friendly air base within rebase range')
    game, unit = clear_unit_missions_state(game, unit)
    unit.worker_job = None
    unit.worker_progress = 0.0
    passengers = transported_units(game, unit)
    for moved in [unit] + list(passengers):
        moved.previous_x, moved.previous_y = tile.x, tile.y
        moved.x, moved.y = tile.x, tile.y
        moved.facing_override = None
        if moved.id == unit.id:
            moved.transported_by = base.carrier
            moved.fortified = base.carrier is not None
            moved.movement_remaining = 0.0
        game = store_moved_unit(game, moved)
    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules, game.ownership,
                                        game.visibility, only_owner=unit.owner)
    return game, base
