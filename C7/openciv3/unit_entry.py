"""Read-only movement intent and transport selection; no combat or movement mutation."""
from collections import defaultdict, deque
from enum import Enum, auto

from .game_state import GameState
from strategy.grid import distance
from .unit_rules import UnitAbility, UnitDomain, UnitOrder, UnitPrototype
from .units import Unit
from .world import Overlay, Tile


class EntryIntent(Enum):
    DISABLED = auto()
    MOVE_FREELY = auto()
    FIGHT = auto()
    LOAD = auto()
    UNLOAD = auto()
    NOTICE_UNIT = auto()
    NOTICE_CITY = auto()
    NOTICE_ALLIANCE = auto()
    WAR_DECLARATION = auto()

    @property
    def peaceful(self) -> bool:
        return self in (self.MOVE_FREELY, self.LOAD, self.UNLOAD)

    @property
    def enterable(self) -> bool:
        return self.peaceful or self == self.FIGHT

    @property
    def forceable(self) -> bool:
        return self.enterable or self == self.WAR_DECLARATION


def can_defend_on_land(game: GameState, unit: Unit) -> bool:
    kind = game.scenario.rules.units[unit.prototype]
    return unit.hit_points > 0 and unit.transported_by is None and kind.domain == UnitDomain.LAND and kind.defense > 0


def free_capacity(game: GameState, transport: Unit) -> int:
    return game.scenario.rules.units[transport.prototype].capacity - sum(
        other.transported_by == transport.id and (other.x, other.y) == (transport.x, transport.y)
        for other in game.units)


def transported_units(game: GameState, carrier: Unit) -> tuple[Unit, ...]:
    """Return direct and nested passengers in parent-before-child order."""
    by_carrier: dict[int, list[Unit]] = defaultdict(list)
    for unit in game.units:
        if unit.transported_by is not None:
            by_carrier[unit.transported_by].append(unit)
    pending = deque(by_carrier.get(carrier.id, []))
    passengers: list[Unit] = []
    seen = {carrier.id}
    while pending:
        passenger = pending.popleft()
        if passenger.id in seen:
            raise ValueError('Invalid transport chain')
        seen.add(passenger.id)
        passengers.append(passenger)
        pending.extend(by_carrier.get(passenger.id, []))
    return tuple(passengers)


def can_carry(transport: UnitPrototype, passenger: UnitPrototype) -> bool:
    if passenger.abilities & UnitAbility.TACTICAL_MISSILE:
        return bool(transport.abilities & UnitAbility.CAN_CARRY_TACTICAL_MISSILES)
    if passenger.domain == UnitDomain.AIR:
        return bool(transport.abilities & UnitAbility.CAN_CARRY_AIRCRAFT)
    if passenger.domain != UnitDomain.LAND:
        return False
    if transport.abilities & UnitAbility.CAN_CARRY_FOOT_UNITS_ONLY:
        return bool(passenger.abilities & UnitAbility.FOOT_SOLDIER)
    return not bool(transport.abilities & (UnitAbility.CAN_CARRY_AIRCRAFT | UnitAbility.CAN_CARRY_TACTICAL_MISSILES))


def transports_to_board(game: GameState, unit: Unit, tile: Tile) -> list[Unit]:
    rules = game.scenario.rules
    kind = rules.units[unit.prototype]
    if (unit.transported_by is not None or kind.domain != UnitDomain.LAND or not kind.orders & UnitOrder.LOAD
            or any(other.transported_by == unit.id for other in game.units)):
        return []
    candidates = [other for other in game.units
                  if other.id != unit.id and other.owner == unit.owner
                  and other.hit_points > 0 and other.transported_by is None
                  and (other.x, other.y) == (tile.x, tile.y)
                  and rules.units[other.prototype].capacity > 0
                  and rules.units[other.prototype].orders & UnitOrder.UNLOAD
                  and can_carry(rules.units[other.prototype], kind)
                  and free_capacity(game, other) > 0]
    return sorted(candidates, key=lambda transport: (
        free_capacity(game, transport) == rules.units[transport.prototype].capacity,
        -rules.units[transport.prototype].capacity,
        free_capacity(game, transport) - rules.units[transport.prototype].capacity))


def resolve_entry(game: GameState, unit: Unit, tile: Tile | None, *, respect_fog: bool = True) -> EntryIntent:
    """Resolve the legacy command intent, including human fog-of-war behavior.

    This does not validate adjacency or available movement points: callers also
    use it to assess distant destinations before constructing paths.
    """
    if tile is None:
        return EntryIntent.DISABLED
    rules = game.scenario.rules
    kind = rules.units[unit.prototype]
    if kind.abilities & UnitAbility.IMMOBILE or kind.domain == UnitDomain.AIR:
        return EntryIntent.DISABLED
    player = game.players[unit.owner]
    knowledge = game.visibility[unit.owner]
    point = (tile.x, tile.y)
    if respect_fog and player.human and point not in knowledge.known:
        return EntryIntent.MOVE_FREELY
    fogged = respect_fog and player.human and point not in knowledge.visible
    terrain_index = knowledge.known_terrain.get(point, tile.overlay_terrain) if fogged else tile.overlay_terrain
    terrain = rules.terrains[terrain_index]
    overlays = knowledge.known_overlays.get(point, Overlay(0)) if fogged else tile.overlays
    camp = bool(overlays & Overlay.BARBARIAN_CAMP)
    blocked_for_unit = False
    if terrain.impassable_to is None:
        blocked_for_unit = (terrain.impassable_by_wheeled and bool(kind.abilities & UnitAbility.WHEELED)
                            and not bool(overlays & (Overlay.ROAD | Overlay.RAILROAD)))
    else:
        blocked_for_unit = next((not bool(overlays & allows) for ability, allows in terrain.impassable_to
                                 if kind.abilities & ability), False)
    impassable = terrain.impassable or blocked_for_unit
    if impassable and not camp:
        return EntryIntent.DISABLED
    city = next((city for city in game.cities if (city.x, city.y) == point), None)
    land = tile.base_terrain not in (11, 12, 13)
    if kind.domain == UnitDomain.SEA and land:
        return EntryIntent.MOVE_FREELY if city is not None and city.owner == unit.owner else EntryIntent.DISABLED
    if not fogged and not land and city is None and transports_to_board(game, unit, tile):
        return EntryIntent.LOAD
    if kind.domain == UnitDomain.LAND and not land:
        return EntryIntent.DISABLED
    peaceful_entry = EntryIntent.UNLOAD if land and unit.transported_by is not None else EntryIntent.MOVE_FREELY
    foreign_city = city is not None and city.owner != unit.owner
    active = point in knowledge.visible
    if fogged:
        return EntryIntent.DISABLED if foreign_city else peaceful_entry
    occupants = [other for other in game.units if (other.x, other.y) == point]
    foreigners = [other for other in occupants if other.owner != unit.owner]
    origin = game.world.tile_at(unit.x, unit.y)
    if origin is None:
        raise ValueError("Unit is outside the map")
    adjacent = distance(game.world, origin, tile) == 1
    if player.human and (foreign_city or foreigners) and distance(game.world, origin, tile) > 1:
        return EntryIntent.DISABLED
    combat = kind.attack > 0 or kind.defense > 0
    if not combat:
        if foreigners:
            return EntryIntent.NOTICE_UNIT
        if foreign_city or camp:
            return EntryIntent.NOTICE_CITY
    else:
        if any(game.diplomacy.at_war(unit.owner, other.owner) for other in foreigners) or (
                city is not None and game.diplomacy.at_war(unit.owner, city.owner)):
            return EntryIntent.FIGHT
        foreign_owner = foreigners[0].owner if foreigners else city.owner if foreign_city and city is not None else None
        if foreign_owner is not None:
            if adjacent:
                if game.diplomacy.locked_peace(unit.owner, foreign_owner):
                    return EntryIntent.NOTICE_ALLIANCE
                return EntryIntent.WAR_DECLARATION
            if foreign_city or active:
                return EntryIntent.DISABLED
    if land and city is None and occupants and transports_to_board(game, unit, tile):
        return EntryIntent.LOAD
    return peaceful_entry
