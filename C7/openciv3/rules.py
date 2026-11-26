"""Typed Conquests research, resource, and terrain rules, independent of Godot."""
from dataclasses import dataclass
from enum import Enum, IntEnum, IntFlag
from functools import cached_property

from .binary import Record
from .scenario import Scenario
from .unit_rules import UnitAbility, UnitPrototype
from .government_rules import Government
from .building_rules import Building
from .global_rules import GlobalRules
from .recurring_deals import STANDARD_DEAL_TURNS
from .world import Overlay
from civ.economy import Yield as Yield


class TechnologyEffect(IntFlag):
    DIPLOMATS = 1 << 0
    IRRIGATION_EVERYWHERE = 1 << 1
    BRIDGES = 1 << 2
    DISABLE_DISEASES = 1 << 3
    CONSCRIPTION = 1 << 4
    MOBILIZATION = 1 << 5
    RECYCLING = 1 << 6
    PRECISION_BOMBING = 1 << 7
    MUTUAL_PROTECTION = 1 << 8
    RIGHT_OF_PASSAGE = 1 << 9
    MILITARY_ALLIANCES = 1 << 10
    TRADE_EMBARGOES = 1 << 11
    DOUBLE_WEALTH = 1 << 12
    SEA_TRADE = 1 << 13
    OCEAN_TRADE = 1 << 14
    MAP_TRADING = 1 << 15
    COMMUNICATION_TRADING = 1 << 16
    OPTIONAL_FOR_ERA = 1 << 17
    DOUBLE_WORKER_RATE = 1 << 18
    CANNOT_TRADE = 1 << 19
    SACRIFICE = 1 << 20
    FIRST_DISCOVERY_BONUS = 1 << 21
    REVEAL_WORLD = 1 << 22


@dataclass(frozen=True)
class Technology:
    name: str
    civilopedia_entry: str
    cost: int
    era: int
    icon: int
    x: int
    y: int
    prerequisites: tuple[int, ...]
    effects: TechnologyEffect
    flavors: int
    media_key: str = ""
    small_icon_path: str = ""

    @classmethod
    def from_record(cls, record: Record) -> "Technology":
        return cls(record.text(4, 32), record.text(36, 32),
                   record.integer(68), record.integer(72), record.integer(76),
                   record.integer(80), record.integer(84),
                   tuple(value for offset in range(88, 104, 4)
                         if (value := record.integer(offset)) >= 0),
                   TechnologyEffect(int.from_bytes(record.bytes(104, 4), "little")),
                   record.integer(108))


class ResourceKind(IntEnum):
    BONUS = 0
    LUXURY = 1
    STRATEGIC = 2


@dataclass(frozen=True)
class Resource:
    name: str
    civilopedia_entry: str
    kind: ResourceKind
    appearance_ratio: int
    disappearance_probability: int
    icon: int
    prerequisite: int
    bonus: Yield

    @classmethod
    def from_record(cls, record: Record) -> "Resource":
        return cls(record.text(4, 24), record.text(28, 32), ResourceKind(record.integer(60)),
                   record.integer(64), record.integer(68), record.integer(72), record.integer(76),
                   Yield(record.integer(80), record.integer(84), record.integer(88)))


@dataclass(frozen=True)
class ImprovementYields:
    irrigation: Yield
    mine: Yield
    road: Yield
    railroad: Yield


class FoliageAction(IntEnum):
    NONE = -1
    PLANT_FOREST = 5
    CLEAR_FOREST = 6
    CLEAR_WETLANDS = 7


@dataclass(frozen=True)
class Terrain:
    name: str
    civilopedia_entry: str
    possible_resources: tuple[int, ...]
    irrigation_bonus: int
    mining_bonus: int
    road_bonus: int
    defense_bonus: int
    movement_cost: int
    yields: Yield
    worker_job: int
    pollution_effect: int
    allow_cities: bool
    allow_colonies: bool
    impassable: bool
    impassable_by_wheeled: bool
    allow_airfields: bool
    allow_forts: bool
    allow_outposts: bool
    allow_radar_towers: bool
    landmark_enabled: bool
    landmark_yields: Yield
    landmark_irrigation_bonus: int
    landmark_mining_bonus: int
    landmark_road_bonus: int
    landmark_movement_cost: int
    landmark_defense_bonus: int
    landmark_name: str
    landmark_civilopedia_entry: str
    flags: int
    disease_strength: int
    improvement_yields: ImprovementYields | None = None
    extra_improvement_yields: tuple[tuple[Overlay, Yield], ...] = ()
    impassable_to: tuple[tuple[UnitAbility, Overlay], ...] | None = None
    allowed_base_terrains: frozenset[int] | None = None
    sight_height: int | None = None

    @property
    def improvements(self) -> ImprovementYields:
        if self.improvement_yields is not None:
            return self.improvement_yields
        road = Yield(0, 0, max(0, self.road_bonus))
        return ImprovementYields(Yield(max(0, self.irrigation_bonus), 0, 0),
                                 Yield(0, max(0, self.mining_bonus), 0), road, road)

    @classmethod
    def from_record(cls, record: Record) -> "Terrain":
        count = record.integer(4)
        if count < 0:
            raise ValueError("Invalid TERR resource count")
        bitmap_size = (count + 7) // 8
        bitmap = record.bytes(8, bitmap_size)
        # Variable resource bits precede the fixed-width terrain fields.
        data = Record(memoryview(record.bytes(8 + bitmap_size, 225)), "TERR", record.encoding)
        permissions = data.bytes(104, 8)
        possible = tuple(i for i in range(count) if bitmap[i // 8] & (1 << (i % 8)))
        return cls(data.text(0, 32), data.text(32, 32), possible,
                   data.integer(64), data.integer(68), data.integer(72), data.integer(76), data.integer(80),
                   Yield(data.integer(84), data.integer(88), data.integer(92)),
                   data.integer(96), data.integer(100),
                   bool(permissions[0]), bool(permissions[1]), bool(permissions[2]), bool(permissions[3]),
                   bool(permissions[4]), bool(permissions[5]), bool(permissions[6]), bool(permissions[7]),
                   bool(data.bytes(116, 1)[0]),
                   Yield(data.integer(117), data.integer(121), data.integer(125)),
                   data.integer(129), data.integer(133), data.integer(137), data.integer(141), data.integer(145),
                   data.text(149, 32), data.text(181, 32), data.integer(217), data.integer(221))


@dataclass(frozen=True)
class ExperienceLevel:
    name: str
    base_hit_points: int
    retreat_bonus: float
    promotion_chance: float | None = None

    @classmethod
    def from_record(cls, record: Record) -> "ExperienceLevel":
        return cls(record.text(4, 32), record.integer(36), record.integer(40))


@dataclass(frozen=True)
class CitizenType:
    default_citizen: bool
    singular_name: str
    civilopedia_entry: str
    plural_name: str
    prerequisite: int
    luxuries: int
    research: int
    taxes: int
    corruption: int
    construction: int

    @classmethod
    def from_record(cls, record: Record) -> "CitizenType":
        return cls(record.integer(4) != 0, record.text(8, 32), record.text(40, 32), record.text(72, 32),
                   record.integer(104), record.integer(108), record.integer(112), record.integer(116),
                   record.integer(120), record.integer(124))


class WorkerScore(Enum):
    DEFAULT = 'default'
    CLEAR_WETLANDS = 'clear_wetlands'
    RAILROAD = 'railroad'
    CLEAR_FOREST = 'clear_forest'
    YIELD_IMPROVEMENT = 'yield_improvement'
    ROAD = 'road'


class WorkerValidator(Enum):
    MINE = 'mine'
    IRRIGATE = 'irrigate'
    CLEAR_FOREST = 'clear_forest'
    CLEAR_WETLANDS = 'clear_wetlands'


class WorkerEffect(Enum):
    CLEAR_FOREST = 'clear_forest'
    CLEAR_WETLANDS = 'clear_wetlands'


@dataclass(frozen=True)
class WorkerJob:
    name: str
    civilopedia_entry: str
    turns_to_complete: int
    prerequisite: int
    required_resources: tuple[int, ...]
    order: str
    animation: str = ''
    ai_score: WorkerScore | None = None
    validators: tuple[WorkerValidator, ...] | None = None
    effects: tuple[WorkerEffect, ...] | None = None
    improvement: Overlay | None = None

    @classmethod
    def from_record(cls, record: Record) -> "WorkerJob":
        return cls(record.text(4, 32), record.text(36, 32), record.integer(68), record.integer(72),
                   tuple(value for offset in (76, 80) if (value := record.integer(offset)) >= 0),
                   record.text(84, 32))


@dataclass(frozen=True)
class RuleCatalog:
    technologies: tuple[Technology, ...]
    resources: tuple[Resource, ...]
    terrains: tuple[Terrain, ...]
    units: tuple[UnitPrototype, ...]
    experience_levels: tuple[ExperienceLevel, ...]
    citizens: tuple[CitizenType, ...]
    worker_jobs: tuple[WorkerJob, ...]
    governments: tuple[Government, ...]
    buildings: tuple[Building, ...]
    global_rules: tuple[GlobalRules, ...]

    @property
    def workable_rank(self) -> int:
        return self.global_rules[0].max_rank_of_workable_tiles if self.global_rules else 2

    @property
    def food_per_citizen(self) -> int:
        return self.global_rules[0].food_consumption_per_citizen if self.global_rules else 2

    @property
    def deal_duration(self) -> int:
        return self.global_rules[0].default_deal_duration if self.global_rules else STANDARD_DEAL_TURNS

    @cached_property
    def unit_upgrade_links(self) -> tuple[frozenset[int], ...]:
        """Resolve BIQ chains across each source unit's available civilizations."""
        units = self.units
        links: list[frozenset[int]] = []
        for index, unit in enumerate(units):
            if unit.upgrade_branches is not None:
                if any(not 0 <= target < len(units) for target in unit.upgrade_branches):
                    raise ValueError('Invalid unit upgrade index')
                links.append(frozenset(unit.upgrade_branches))
                continue
            targets: set[int] = set()
            for civilization in unit.available_to:
                target = unit.upgrade_to
                seen = {index}
                while target >= 0:
                    if target >= len(units):
                        raise ValueError('Invalid unit upgrade index')
                    if target in seen:
                        raise ValueError('Cyclic unit upgrade chain')
                    seen.add(target)
                    if civilization in units[target].available_to:
                        targets.add(target)
                        break
                    target = units[target].upgrade_to
            links.append(frozenset(targets))
        return tuple(links)

    @classmethod
    def from_scenarios(cls, scenario: Scenario, defaults: Scenario) -> "RuleCatalog":
        def records(section: str) -> list[Record]:
            source = scenario if section in scenario.sections else defaults
            return [Record(data, section, source.encoding) for data in source.sections.get(section, [])]

        return cls(tuple(Technology.from_record(record) for record in records("TECH")),
                   tuple(Resource.from_record(record) for record in records("GOOD")),
                   tuple(Terrain.from_record(record) for record in records("TERR")),
                   tuple(UnitPrototype.from_record(record) for record in records("PRTO")),
                   tuple(ExperienceLevel.from_record(record) for record in records("EXPR")),
                   tuple(CitizenType.from_record(record) for record in records("CTZN")),
                   tuple(WorkerJob.from_record(record) for record in records("TFRM")),
                   tuple(Government.from_record(record) for record in records("GOVT")),
                   tuple(Building.from_record(record) for record in records("BLDG")),
                   tuple(GlobalRules.from_record(record) for record in records("RULE")))
