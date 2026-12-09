"""Typed map and placement data from Conquests scenario sections."""
from dataclasses import dataclass, replace
from enum import IntEnum, IntFlag
from functools import cached_property

from .binary import Record
from .scenario import Scenario
from strategy.random import MapRandom


class OwnerKind(IntEnum):
    NONE = 0
    BARBARIAN = 1
    CIVILIZATION = 2
    PLAYER_SLOT = 3


class Overlay(IntFlag):
    ROAD = 1
    RAILROAD = 2
    MINE = 4
    IRRIGATION = 8
    FORTRESS = 16
    GOODY_HUT = 32
    POLLUTION = 64
    BARBARIAN_CAMP = 128
    CRATERS = 1 << 8
    BARRICADE = 1 << 28
    AIRFIELD = 1 << 29
    RADAR_TOWER = 1 << 30
    OUTPOST = 1 << 31
    COBBLESTONE_ROAD = 1 << 32


LAND_ROUTES = Overlay.ROAD | Overlay.COBBLESTONE_ROAD | Overlay.RAILROAD
ROAD_SURFACES = Overlay.ROAD | Overlay.COBBLESTONE_ROAD


OVERLAY_KEYS = {
    'road': Overlay.ROAD, 'railroad': Overlay.RAILROAD, 'mine': Overlay.MINE,
    'cobblestoneRoad': Overlay.COBBLESTONE_ROAD,
    'irrigation': Overlay.IRRIGATION, 'fortress': Overlay.FORTRESS,
    'goodyHut': Overlay.GOODY_HUT, 'pollution': Overlay.POLLUTION,
    'barbarianCamp': Overlay.BARBARIAN_CAMP, 'craters': Overlay.CRATERS,
    'barricade': Overlay.BARRICADE, 'airfield': Overlay.AIRFIELD,
    'radarTower': Overlay.RADAR_TOWER, 'outpost': Overlay.OUTPOST,
}
IMPROVEMENT_UPGRADES = {
    Overlay.RAILROAD: Overlay.ROAD, Overlay.COBBLESTONE_ROAD: Overlay.ROAD, Overlay.BARRICADE: Overlay.FORTRESS,
}


@dataclass(frozen=True)
class Tile:
    x: int
    y: int
    resource: int
    texture_index: int
    texture_file: int
    base_terrain: int
    overlay_terrain: int
    continent: int
    river_connections: int
    overlays: Overlay
    bonuses: int
    fog_of_war: int
    city: int
    colony: int
    barbarian_tribe: int
    victory_point: bool
    ruin: int
    border: int
    freshwater: bool | None = None
    installation_owner: int | None = None

    @classmethod
    def from_record(cls, record: Record, index: int, width: int) -> "Tile":
        value = record.bytes(0, 49)
        y, column = divmod(index, width // 2)
        def short(offset: int) -> int:
            return int.from_bytes(value[offset:offset + 2], "little", signed=True)
        return cls(column * 2 + y % 2, y, record.integer(6), value[10], value[11],
                   value[38] & 15, value[38] >> 4, short(24), value[4],
                   Overlay(int.from_bytes(value[33:37], "little")),
                   int.from_bytes(value[43:47], "little"), short(41), short(20), short(22),
                   short(18), short(27) == 0, record.integer(29), value[5])

    @property
    def active_overlays(self) -> Overlay:
        """Use the highest improvement in each upgrade chain."""
        flags = int(self.overlays)
        for upgrade, base in IMPROVEMENT_UPGRADES.items():
            if flags & upgrade:
                flags &= ~int(base)
        return Overlay(flags)

    @property
    def bonus_grassland(self) -> bool:
        return bool(self.bonuses & 1)

    @property
    def player_start(self) -> bool:
        return bool(self.bonuses & 8)

    @property
    def landmark(self) -> bool:
        return bool(self.bonuses & (1 << 25))


@dataclass(frozen=True)
class PlacedUnit:
    owner_kind: OwnerKind
    experience: int
    owner: int
    prototype: int
    ai_strategy: int
    x: int
    y: int
    name: str
    use_civilization_king: bool

    @classmethod
    def from_record(cls, record: Record) -> "PlacedUnit":
        return cls(OwnerKind(record.integer(36)), record.integer(40), record.integer(44),
                   record.integer(48), record.integer(52), record.integer(56), record.integer(60),
                   record.text(64, 57), record.integer(121) == 1)


@dataclass(frozen=True)
class PlacedCity:
    walls: bool
    palace: bool
    name: str
    owner_kind: OwnerKind
    buildings: tuple[int, ...]
    culture: int
    owner: int
    size: int
    x: int
    y: int
    level: int
    border_level: int
    auto_name: bool

    @classmethod
    def from_record(cls, record: Record) -> "PlacedCity":
        count = record.count(34, 4)
        tail = 38 + 4 * count
        return cls(record.bytes(4, 1)[0] != 0, record.bytes(5, 1)[0] != 0, record.text(6, 24),
                   OwnerKind(record.integer(30)), tuple(record.integer(38 + 4 * i) for i in range(count)),
                   record.integer(tail), record.integer(tail + 4), record.integer(tail + 8),
                   record.integer(tail + 12), record.integer(tail + 16), record.integer(tail + 20),
                   record.integer(tail + 24), record.integer(tail + 28) == 1)


@dataclass(frozen=True)
class StartingLocation:
    owner_kind: OwnerKind
    owner: int
    x: int
    y: int


UnitSightKey = tuple[tuple[int, int], int | None, tuple[int | None, ...]]

@dataclass(frozen=True)
class WorldMap:
    width: int
    height: int
    wrap_x: bool
    wrap_y: bool
    polar_ice: bool
    seed: int
    civilization_count: int
    civilization_distance: int
    resources: tuple[int, ...]
    tiles: tuple[Tile, ...]
    cities: tuple[PlacedCity, ...]
    units: tuple[PlacedUnit, ...]
    starts: tuple[StartingLocation, ...]
    biq_river_crossings: bool = False

    @cached_property
    def freshwater_tiles(self) -> frozenset[tuple[int, int]]:
        from .hydrology import classify_freshwater

        return classify_freshwater(self)

    @cached_property
    def outposts(self) -> tuple[Tile, ...]:
        return tuple(tile for tile in self.tiles if tile.overlays & Overlay.OUTPOST)

    @cached_property
    def _neighbors_by_point(self) -> dict[tuple[int, int], tuple[Tile, ...]]:
        return {}

    @cached_property
    def unit_sight_cache(self) -> dict[UnitSightKey, frozenset[tuple[int, int]]]:
        # A replaced world gets a fresh cache, including after a terrain change.
        return {}

    @classmethod
    def from_scenario(cls, scenario: Scenario) -> "WorldMap":
        def records(section: str) -> list[Record]:
            return [Record(data, section, scenario.encoding) for data in scenario.sections.get(section, [])]

        maps = records("WMAP")
        if len(maps) != 1:
            raise ValueError("A scenario with tiles must contain one WMAP record")
        record = maps[0]
        count = record.count(4, 4)
        offset = count * 4
        width, height = record.integer(32 + offset), record.integer(12 + offset)
        if width <= 0 or width % 2 or height <= 0:
            raise ValueError("Invalid staggered-grid map dimensions")
        tiles = records("TILE")
        if len(tiles) != width // 2 * height:
            raise ValueError("TILE record count does not match WMAP dimensions")
        flags = record.bytes(168 + offset, 1)[0]
        result = cls(width, height, bool(flags & 1), bool(flags & 2), bool(flags & 4),
                     record.integer(164 + offset), record.integer(20 + offset), record.integer(16 + offset),
                     tuple(record.integer(8 + 4 * i) for i in range(count)),
                     tuple(Tile.from_record(tile, i, width) for i, tile in enumerate(tiles)),
                     tuple(PlacedCity.from_record(city) for city in records("CITY")),
                     tuple(PlacedUnit.from_record(unit) for unit in records("UNIT")),
                     tuple(StartingLocation(OwnerKind(start.integer(4)), start.integer(8),
                                            start.integer(12), start.integer(16)) for start in records("SLOC")),
                     biq_river_crossings=True)
        for city in result.cities:
            if result.tile_at(city.x, city.y) is None:
                raise ValueError(f"Placement is outside the map: ({city.x}, {city.y})")
        for unit in result.units:
            if result.tile_at(unit.x, unit.y) is None:
                raise ValueError(f"Placement is outside the map: ({unit.x}, {unit.y})")

        claimed = {(tile.x, tile.y) for start in result.starts
                   if (tile := result.tile_at(start.x, start.y)) is not None}
        starts: list[StartingLocation] = []
        for start in result.starts:
            if result.tile_at(start.x, start.y) is None:
                # Some BIQs store a start one column off the staggered grid.
                # The marked TILE identifies the intended position.
                candidates = {(tile.x, tile.y) for x in (start.x - 1, start.x + 1)
                              if (tile := result.tile_at(x, start.y)) is not None
                              and tile.player_start} - claimed
                if (not 0 <= start.x < width or not 0 <= start.y < height
                        or len(candidates) != 1):
                    raise ValueError(f"Placement is outside the map: ({start.x}, {start.y})")
                x, y = candidates.pop()
                claimed.add((x, y))
                start = replace(start, x=x, y=y)
            starts.append(start)
        return replace(result, starts=tuple(starts))

    def tile_at(self, x: int, y: int) -> Tile | None:
        if self.wrap_x:
            x %= self.width
        if self.wrap_y:
            y %= self.height
        if not (0 <= x < self.width and 0 <= y < self.height) or x % 2 != y % 2:
            return None
        return self.tiles[y * (self.width // 2) + x // 2]

    def neighbors(self, tile: Tile) -> tuple[Tile, ...]:
        point = tile.x, tile.y
        cache = self._neighbors_by_point
        neighbors = cache.get(point)
        if neighbors is None:
            offsets = ((0, -2), (1, -1), (2, 0), (1, 1), (0, 2), (-1, 1), (-2, 0), (-1, -1))
            adjacent: list[Tile] = []
            for dx, dy in offsets:
                neighbor = self.tile_at(tile.x + dx, tile.y + dy)
                if neighbor is not None:
                    adjacent.append(neighbor)
            neighbors = tuple(adjacent)
            cache[point] = neighbors
        return neighbors


def shuffled_tiles(random: MapRandom, values: list[Tile]) -> list[Tile]:
    for index in range(len(values) - 1):
        other = random.next_range(index, len(values))
        values[index], values[other] = values[other], values[index]
    return values


def resolve_owner(kind: OwnerKind, owner: int, assigned: tuple[int, ...], civ_count: int) -> int | None:
    if kind == OwnerKind.NONE:
        return None
    if kind == OwnerKind.BARBARIAN:
        return 0
    if kind == OwnerKind.PLAYER_SLOT:
        if not 0 <= owner < len(assigned):
            raise ValueError(f"Invalid player-slot owner: {owner}")
        owner = assigned[owner]
    if not 0 <= owner < civ_count:
        raise ValueError(f"Invalid civilization owner: {owner}")
    return owner
