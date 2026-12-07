"""Read-only movement intent and transport selection; no combat or movement mutation."""
from collections import defaultdict, deque
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum, auto

from .cities import City
from .game_state import GameState
from .hydrology import is_water
from .treasure import is_treasure
from strategy.grid_geometry import distance
from .unit_rules import UnitAbility, UnitDomain, UnitOrder, UnitPrototype
from .units import Unit
from .world import Overlay, Tile


@dataclass(frozen=True)
class EntryIndex:
    """Tile occupancy for one path search before any unit or city moves."""

    cities: dict[tuple[int, int], City]
    units: dict[tuple[int, int], list[Unit]]
    carriers: set[int]
    city_owners: dict[int, int]

    @classmethod
    def from_game(cls, game: GameState) -> "EntryIndex":
        cities: dict[tuple[int, int], City] = {}
        for city in game.cities:
            cities.setdefault((city.x, city.y), city)
        units: dict[tuple[int, int], list[Unit]] = defaultdict(list)
        carriers: set[int] = set()
        for unit in game.units:
            units[unit.x, unit.y].append(unit)
            if unit.transported_by is not None and not is_treasure(game, unit):
                carriers.add(unit.transported_by)
        city_owners = {city.id: city.owner for city in game.cities} if game.diplomacy.experimental else {}
        return cls(cities, units, carriers, city_owners)

    def city_at(self, point: tuple[int, int]) -> City | None:
        return self.cities.get(point)

    def units_at(self, point: tuple[int, int]) -> Sequence[Unit]:
        return self.units.get(point, [])

    def carries_units(self, identifier: int) -> bool:
        return identifier in self.carriers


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
    NOTICE_AMPHIBIOUS = auto()
    NOTICE_PASSAGE = auto()

    @property
    def peaceful(self) -> bool:
        return self in (self.MOVE_FREELY, self.LOAD, self.UNLOAD)

    @property
    def enterable(self) -> bool:
        return self.peaceful or self == self.FIGHT

    @property
    def forceable(self) -> bool:
        return self.enterable or self == self.WAR_DECLARATION


def movement_denial_message(intent: EntryIntent) -> str:
    if intent is EntryIntent.NOTICE_UNIT:
        return "Non-combat units cannot attack."
    if intent is EntryIntent.NOTICE_CITY:
        return "Only combat units can capture cities and improvements."
    if intent is EntryIntent.NOTICE_ALLIANCE:
        return "You cannot attack a member of your alliance."
    if intent is EntryIntent.NOTICE_AMPHIBIOUS:
        return "Only amphibious units can attack from a transport at sea."
    if intent is EntryIntent.NOTICE_PASSAGE:
        return "You need a Right of Passage agreement to enter this territory."
    return ""


def can_defend_on_land(game: GameState, unit: Unit) -> bool:
    kind = game.scenario.rules.units[unit.prototype]
    return unit.hit_points > 0 and unit.transported_by is None and kind.domain == UnitDomain.LAND and kind.defense > 0


def can_escort_settler(game: GameState, unit: Unit) -> bool:
    kind = game.scenario.rules.units[unit.prototype]
    return can_defend_on_land(game, unit) and kind.movement > 0 and not kind.abilities & UnitAbility.IMMOBILE


def has_hidden_nationality(game: GameState, unit: Unit) -> bool:
    return bool(game.scenario.rules.units[unit.prototype].abilities & UnitAbility.HIDDEN_NATIONALITY)


def can_attack_unit(game: GameState, attacker: Unit, defender: Unit) -> bool:
    """Hidden units can fight outside foreign cities without changing diplomacy."""
    if attacker.owner == defender.owner:
        return False
    if game.diplomacy.at_war(attacker.owner, defender.owner):
        return True
    return ((has_hidden_nationality(game, attacker) or has_hidden_nationality(game, defender))
            and not game.diplomacy.locked_peace(attacker.owner, defender.owner)
            and not any((city.x, city.y) == (defender.x, defender.y) and city.owner != attacker.owner
                        for city in game.cities))


def free_capacity(game: GameState, transport: Unit, *, occupants: Sequence[Unit] | None = None) -> int:
    return game.scenario.rules.units[transport.prototype].capacity - sum(
        other.transported_by == transport.id and (other.x, other.y) == (transport.x, transport.y)
        and not is_treasure(game, other)
        for other in (game.units if occupants is None else occupants))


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


def _units_at(game: GameState, point: tuple[int, int], index: EntryIndex | None) -> Sequence[Unit]:
    if index is None:
        return [other for other in game.units if (other.x, other.y) == point]
    return index.units_at(point)


def transports_to_board(game: GameState, unit: Unit, tile: Tile, *, index: EntryIndex | None = None) -> list[Unit]:
    rules = game.scenario.rules
    kind = rules.units[unit.prototype]
    if (unit.transported_by is not None or kind.domain not in (UnitDomain.LAND, UnitDomain.AIR)
            or not kind.orders & UnitOrder.LOAD):
        return []
    has_cargo = (any(other.transported_by == unit.id and not is_treasure(game, other) for other in game.units) if index is None
                 else index.carries_units(unit.id))
    if has_cargo:
        return []
    occupants = _units_at(game, (tile.x, tile.y), index)
    candidates = [(other, free_capacity(game, other, occupants=occupants)) for other in occupants
                  if other.id != unit.id and other.owner == unit.owner
                  and other.hit_points > 0 and other.transported_by is None
                  and rules.units[other.prototype].capacity > 0
                  and rules.units[other.prototype].orders & UnitOrder.UNLOAD
                  and can_carry(rules.units[other.prototype], kind)]
    # Match the C# ordering: empty transports first, then the most free berths.
    ranked = sorted(((transport, free) for transport, free in candidates if free > 0),
                    key=lambda option: (option[1] < rules.units[option[0].prototype].capacity, -option[1]))
    return [transport for transport, _ in ranked]


def entry_opponent(game: GameState, unit: Unit, tile: Tile) -> int | None:
    point = tile.x, tile.y
    city_owner = next((city.owner for city in game.cities if city.owner != unit.owner
                       and (city.x, city.y) == point), None)
    if city_owner is not None:
        return city_owner
    return next((other.owner for other in game.units if other.owner != unit.owner
                 and (other.x, other.y) == point), None)


def border_closed(game: GameState, traveler: int, point: tuple[int, int],
                  index: EntryIndex | None = None) -> bool:
    diplomacy = game.diplomacy
    if not diplomacy.experimental or (claim := game.ownership.get(point)) is None:
        return False
    host = (next((city.owner for city in game.cities if city.id == claim), None) if index is None
            else index.city_owners.get(claim))
    return (host is not None and host != traveler and not diplomacy.at_war(traveler, host)
            and not diplomacy.has_passage(traveler, host, game.turn))


def resolve_entry(game: GameState, unit: Unit, tile: Tile | None, *, respect_fog: bool = True,
                  index: EntryIndex | None = None) -> EntryIntent:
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
    human = game.is_human_controlled(game.players[unit.owner])
    knowledge = game.visibility[unit.owner]
    point = (tile.x, tile.y)
    if respect_fog and human and point not in knowledge.known:
        return EntryIntent.MOVE_FREELY
    fogged = respect_fog and human and point not in knowledge.visible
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
    city = (next((city for city in game.cities if (city.x, city.y) == point), None) if index is None
            else index.city_at(point))
    foreign_city = city is not None and city.owner != unit.owner
    origin = game.world.tile_at(unit.x, unit.y)
    if origin is None:
        raise ValueError("Unit is outside the map")
    # An attack order against an adjacent city can ask the player to declare
    # war. Closed borders still block peaceful movement into the territory.
    if border_closed(game, unit.owner, point, index) and not (
            foreign_city and not fogged and kind.domain == UnitDomain.LAND and kind.attack > 0
            and distance(game.world, origin, tile) == 1):
        return EntryIntent.NOTICE_PASSAGE
    land = tile.base_terrain not in (11, 12, 13)
    if kind.domain == UnitDomain.SEA and land:
        return EntryIntent.MOVE_FREELY if city is not None and city.owner == unit.owner else EntryIntent.DISABLED
    if not fogged and not land and city is None and transports_to_board(game, unit, tile, index=index):
        return EntryIntent.LOAD
    if kind.domain == UnitDomain.LAND and not land:
        return EntryIntent.DISABLED
    peaceful_entry = EntryIntent.UNLOAD if land and unit.transported_by is not None else EntryIntent.MOVE_FREELY
    active = point in knowledge.visible
    if fogged:
        return EntryIntent.DISABLED if foreign_city else peaceful_entry
    occupants = _units_at(game, point, index)
    foreigners = [other for other in occupants if other.owner != unit.owner]
    steps = distance(game.world, origin, tile)
    adjacent = steps == 1
    at_war_with_city = city is not None and foreign_city and game.diplomacy.at_war(unit.owner, city.owner)
    if human and (foreign_city or foreigners) and steps > 1 and not at_war_with_city:
        return EntryIntent.DISABLED
    if kind.attack <= 0:
        if foreigners:
            return EntryIntent.NOTICE_UNIT
        if foreign_city or camp:
            return EntryIntent.NOTICE_CITY
    else:
        can_attack_from_here = (unit.transported_by is None or not is_water(origin)
                                or bool(kind.abilities & UnitAbility.AMPHIBIOUS))
        if any(other.transported_by is None and can_attack_unit(game, unit, other) for other in foreigners) or at_war_with_city:
            return EntryIntent.FIGHT if can_attack_from_here else EntryIntent.NOTICE_AMPHIBIOUS
        if foreign_city or foreigners:
            if adjacent:
                opponent = city.owner if city is not None and foreign_city else foreigners[0].owner
                if game.diplomacy.locked_peace(unit.owner, opponent):
                    return EntryIntent.NOTICE_ALLIANCE
                return EntryIntent.WAR_DECLARATION if can_attack_from_here else EntryIntent.NOTICE_AMPHIBIOUS
            if foreign_city or active:
                return EntryIntent.DISABLED
    if land and city is None and occupants and transports_to_board(game, unit, tile, index=index):
        return EntryIntent.LOAD
    return peaceful_entry
