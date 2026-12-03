"""Typed Conquests setup data; raw sections are retained for the gameplay importer."""
from dataclasses import dataclass, field
from pathlib import Path
from random import Random

from .binary import Record
from .calendar import Calendar, TimeUnit, DEFAULT_SCALE
from .scenario import Scenario
from .world import OwnerKind, WorldMap, resolve_owner
from .world_size import WorldSize
from .rules import RuleCatalog

CITY_ELIMINATION = 1 << 10
REGICIDE = 1 << 11
MASS_REGICIDE = 1 << 12
REGICIDE_MODES = REGICIDE | MASS_REGICIDE
VICTORY_POINT_SCORING = 1 << 13
CAPTURE_THE_UNIT = 1 << 14
WONDER_VICTORY = 1 << 16
REVERSE_CAPTURE_THE_FLAG = 1 << 17

TRAITS: tuple[str, ...] = ("Militaristic", "Commercial", "Expansionist", "Scientific",
                         "Religious", "Industrious", "Agricultural", "Seafaring")
DEFAULT_ERA_IDENTIFIERS = ('ERAS_Ancient_Times', 'ERAS_Middle_Ages', 'ERAS_Industrial_Age', 'ERAS_Modern_Era')


@dataclass(frozen=True)
class Civilization:
    index: int
    name: str
    noun: str
    adjective: str
    leader: str
    leader_title: str
    civilopedia_entry: str
    city_names: tuple[str, ...]
    great_leaders: tuple[str, ...]
    scientific_leaders: tuple[str, ...]
    era_animations: tuple[tuple[str, str], ...]
    culture_group: int
    leader_gender: int
    civilization_gender: int
    aggression: int
    shunned_government: int
    favorite_government: int
    primary_color: int
    secondary_color: int
    starting_techs: tuple[int, ...]
    traits: tuple[str, ...]
    governor_flags: bytes
    plurality: int
    king_unit: int
    flavors: int
    diplomacy_text_index: int

    @property
    def is_barbarian(self) -> bool:
        return self.index == 0

    @classmethod
    def from_record(cls, record: Record, index: int, eras: int) -> "Civilization":
        cities_count = record.count(4, 24)
        cities = tuple(record.text(8 + i * 24, 24) for i in range(cities_count))
        offset = 8 + cities_count * 24
        leader_count = record.count(offset, 32)
        great_leaders = tuple(record.text(offset + 4 + i * 32, 32) for i in range(leader_count))
        text = offset + 4 + leader_count * 32
        animations = tuple((record.text(text + 208 + i * 520, 260),
                            record.text(text + 468 + i * 520, 260)) for i in range(eras))
        attributes = text + 208 + eras * 520
        values = tuple(record.integer(attributes + i * 4) for i in range(13))
        trait_flags = record.bytes(attributes + 52, 1)[0]
        scientists_count = record.count(attributes + 88, 32)
        scientists = tuple(record.text(attributes + 92 + i * 32, 32) for i in range(scientists_count))
        return cls(index, record.text(text + 128, 40), record.text(text + 168, 40),
                   record.text(text + 88, 40), record.text(text, 32), record.text(text + 32, 24),
                   record.text(text + 56, 32), cities, great_leaders, scientists, animations,
                   values[0], values[1], values[2], values[3], values[5], values[6], values[7], values[8],
                   tuple(tech for tech in values[9:13] if tech >= 0),
                   tuple(name for bit, name in enumerate(TRAITS) if trait_flags & (1 << bit)),
                   record.bytes(attributes + 56, 12), record.integer(attributes + 68),
                   record.integer(attributes + 72), record.integer(attributes + 76),
                   record.integer(attributes + 84))


@dataclass(frozen=True)
class Difficulty:
    name: str
    content_citizens: int
    max_ai_anarchy_turns: int
    ai_defensive_units: int
    ai_offensive_units: int
    extra_start_unit_1: int
    extra_start_unit_2: int
    additional_free_support: int
    support_per_settlement: int
    barbarian_attack_bonus: int
    ai_cost_factor: int
    optimal_cities_percent: int
    ai_trade_rate: int
    corruption_percent: int
    military_law: int
    human_cost_factor: int = 10

    @classmethod
    def from_record(cls, record: Record) -> "Difficulty":
        return cls(record.text(4, 64), *(record.integer(68 + i * 4) for i in range(14)))


@dataclass(frozen=True)
class PlayerSlot:
    custom_civ_data: bool
    human_allowed: bool
    name: str
    starting_units: tuple[tuple[int, int], ...]
    leader_gender: int
    starting_techs: tuple[int, ...]
    difficulty: int
    era: int
    cash: int
    government: int
    civilization: int
    color: int
    skip_first_turn: bool
    start_embassies: bool

    @classmethod
    def from_record(cls, record: Record) -> "PlayerSlot":
        units_count = record.count(52, 8)
        units = tuple((record.integer(56 + i * 8), record.integer(60 + i * 8)) for i in range(units_count))
        offset = 56 + units_count * 8
        tech_count = record.count(offset + 4, 4)
        techs = tuple(record.integer(offset + 8 + i * 4) for i in range(tech_count))
        tail = offset + 8 + tech_count * 4
        return cls(record.integer(4) == 1, record.integer(8) == 1, record.text(12, 32),
                   units, record.integer(offset), techs, record.integer(tail),
                   record.integer(tail + 4), record.integer(tail + 8), record.integer(tail + 12),
                   record.integer(tail + 16), record.integer(tail + 20),
                   record.integer(tail + 24) == 1, record.bytes(tail + 32, 1)[0] == 1)


def biq_game_flags(record: Record) -> int:
    offset = record.count(12, 4) * 4
    return int.from_bytes(record.bytes(16 + offset, 3), 'little')


@dataclass(frozen=True)
class ScenarioOptions:
    allowed_civilizations: tuple[int, ...]
    mod_paths: tuple[str, ...]
    victory_flags: int
    start_year: int
    time_unit: int
    turn_limit: int
    alliance_ids: tuple[int, ...]
    alliance_names: tuple[str, ...] = ()
    alliance_wars: frozenset[tuple[int, int]] = frozenset()
    alliance_victory_type: int = 0
    map_visible: bool = False
    start_month: int = 1
    start_week: int = 1
    time_scale: tuple[tuple[int, int], ...] = ((25, 50), (25, 40), (40, 25), (50, 20), (100, 10), (100, 5), (100, 2))
    start_day: int = 1
    start_hour: int = 12
    negative_label: str = 'BC'
    positive_label: str = 'AD'

    @property
    def calendar(self) -> Calendar:
        return Calendar(
            TimeUnit(self.time_unit), self.start_year, self.start_month, self.start_week,
            start_day=self.start_day, start_hour=self.start_hour, scale=self.time_scale,
            negative_label=self.negative_label, positive_label=self.positive_label,
        )

    @classmethod
    def from_record(cls, record: Record, civilization_count: int) -> "ScenarioOptions":
        count = record.count(12, 4)
        civs = tuple(record.integer(16 + i * 4) for i in range(count)) if count else tuple(range(1, civilization_count))
        if any(civ < 0 or civ >= civilization_count for civ in civs):
            raise ValueError("GAME contains an out-of-range civilization")
        offset = count * 4
        search = record.text(120 + offset, 5200)
        alliances = tuple(record.integer(5320 + offset + i * 4) for i in range(count))
        if any(not 0 <= alliance <= 4 for alliance in alliances):
            raise ValueError("GAME contains an invalid alliance ID")
        tail = count * 8
        names = tuple(record.text(5373 + tail + i * 256, 256) for i in range(5))
        wars = frozenset((min(a, b), max(a, b)) for a in range(1, 5) for b in range(1, 5)
                         if a != b and record.integer(6653 + tail + (a * 5 + b) * 4))
        return cls(civs, tuple(path.strip() for path in search.split(";") if path.strip()),
                   biq_game_flags(record), record.integer(52 + offset),
                   record.integer(40 + offset), record.integer(60 + offset), alliances,
                   names, wars, record.integer(6753 + tail), record.bytes(7315 + tail, 1)[0] == 1,
                   record.integer(44 + offset), record.integer(48 + offset),
                   tuple((record.integer(64 + offset + i * 4), record.integer(92 + offset + i * 4)) for i in range(7)))


@dataclass(frozen=True)
class VictoryPointRules:
    limit: int = 50_000
    wonder: int = 10
    unit: int = 10
    research: int = 5
    city: int = 100
    location: int = 25


@dataclass(frozen=True)
class FlagCaptureRules:
    points: int
    gold: int
    capture_any_flag: bool
    deliver_to_location: bool
    respawn_flag_units: bool


@dataclass
class ScenarioDefinition:
    source: Path
    scenario: Scenario
    defaults: Scenario
    civilizations: tuple[Civilization, ...]
    difficulties: tuple[Difficulty, ...]
    slots: tuple[PlayerSlot, ...]
    options: ScenarioOptions
    assigned_civilizations: tuple[int, ...]
    playable: tuple[Civilization, ...]
    seed: int
    world: WorldMap | None
    rules: RuleCatalog
    selected_civilization: str = ""
    selected_difficulty: str = ""
    portrait_paths: dict[str, str] = field(default_factory=dict)
    world_size: WorldSize | None = None

    def colony_owners(self, world: WorldMap) -> dict[tuple[int, int], int]:
        """Resolve the owners of colonies placed in a BIQ."""
        if self.source.suffix.casefold() != '.biq':
            return {}
        owners: dict[tuple[int, int], int] = {}
        for index, raw in enumerate(self.scenario.sections.get('CLNY', [])):
            record = Record(raw, 'CLNY', self.scenario.encoding)
            tile = world.tile_at(record.integer(12), record.integer(16))
            if tile is None or tile.colony != index:
                continue
            owner = resolve_owner(OwnerKind(record.integer(4)), record.integer(8),
                                  self.assigned_civilizations, len(self.civilizations))
            if owner is not None:
                owners[tile.x, tile.y] = owner
        return owners

    def era_identifier(self, era: int) -> str:
        source = self.scenario if 'ERAS' in self.scenario.sections else self.defaults
        eras = source.sections.get('ERAS', [])
        if not eras and 0 <= era < len(DEFAULT_ERA_IDENTIFIERS):
            return DEFAULT_ERA_IDENTIFIERS[era]
        return Record(eras[era], 'ERAS', source.encoding).text(68, 32) if 0 <= era < len(eras) else ''

    @property
    def domination_limits(self) -> tuple[int, int]:
        source = self.scenario if 'GAME' in self.scenario.sections else self.defaults
        rows = source.sections.get('GAME', [])
        if not rows:
            return 66, 66
        record = Record(rows[0], 'GAME', source.encoding)
        if record.integer(8):
            return 66, 66
        offset = record.count(12, 4) * 8
        area, population = record.integer(5336 + offset), record.integer(5340 + offset)
        return (area if 1 <= area <= 100 else 66,
                population if 1 <= population <= 100 else 66)

    @property
    def victory_point_rules(self) -> VictoryPointRules | None:
        if not self.options.victory_flags & (VICTORY_POINT_SCORING | WONDER_VICTORY | REVERSE_CAPTURE_THE_FLAG):
            return None
        source = self.scenario if 'GAME' in self.scenario.sections else self.defaults
        rows = source.sections.get('GAME', [])
        if not rows:
            return VictoryPointRules()
        record = Record(rows[0], 'GAME', source.encoding)
        if record.integer(8):
            return VictoryPointRules()
        offset = record.count(12, 4) * 8
        limit = record.integer(5320 + offset)
        return VictoryPointRules(
            limit if limit > 0 else VictoryPointRules().limit,
            *(max(0, record.integer(field + offset)) for field in range(5344, 5364, 4)),
        )

    @property
    def flag_capture_rules(self) -> FlagCaptureRules | None:
        flags = self.options.victory_flags
        if not flags & (CAPTURE_THE_UNIT | REVERSE_CAPTURE_THE_FLAG):
            return None
        source = self.scenario if 'GAME' in self.scenario.sections else self.defaults
        rows = source.sections.get('GAME', [])
        if not rows:
            return None
        record = Record(rows[0], 'GAME', source.encoding)
        if record.integer(8):
            return None
        offset = record.count(12, 4) * 8
        return FlagCaptureRules(
            max(0, record.integer(5364 + offset)), max(0, record.integer(7311 + offset)),
            bool(record.bytes(7310 + offset, 1)[0]), bool(flags & REVERSE_CAPTURE_THE_FLAG),
            bool(record.integer(7306 + offset)),
        )

    @property
    def city_elimination_limit(self) -> int:
        source = self.scenario if 'GAME' in self.scenario.sections else self.defaults
        rows = source.sections.get('GAME', [])
        if not rows:
            return 1
        record = Record(rows[0], 'GAME', source.encoding)
        if record.integer(8):
            return 1
        return max(1, record.integer(5324 + record.count(12, 4) * 8))

    @property
    def cultural_limits(self) -> tuple[int, int]:
        """Return the single-city and empire-wide cultural victory thresholds."""
        source = self.scenario if 'GAME' in self.scenario.sections else self.defaults
        rows = source.sections.get('GAME', [])
        if rows:
            record = Record(rows[0], 'GAME', source.encoding)
            if not record.integer(8):
                offset = record.count(12, 4) * 8
                city, empire = record.integer(5328 + offset), record.integer(5332 + offset)
                if city > 0 and empire > 0:
                    return city, empire
        source = self.scenario if 'WSIZ' in self.scenario.sections else self.defaults
        sizes = source.sections.get('WSIZ', [])
        if len(sizes) == 5:
            for row, limit in zip(sizes, (60_000, 80_000, 100_000, 130_000, 160_000), strict=True):
                if self.world_size == WorldSize.from_record(Record(row, 'WSIZ', source.encoding)):
                    return 20_000, limit
        size_name = self.world_size.name.casefold() if self.world_size is not None else ''
        return 20_000, {'tiny': 60_000, 'small': 80_000, 'large': 130_000, 'huge': 160_000}.get(size_name, 100_000)

    @property
    def era_count(self) -> int:
        eras = self.scenario.sections.get('ERAS')
        if eras is None:
            eras = self.defaults.sections.get('ERAS')
        if eras is not None:
            return len(eras)
        return max((technology.era for technology in self.rules.technologies), default=0) + 1

    def select(self, civilization: str, difficulty: str) -> None:
        self.select_state(civilization, difficulty)

    def select_state(self, civilization: str, difficulty: str) -> "ScenarioDefinition":
        if civilization not in {civ.name for civ in self.playable}:
            raise ValueError(f"Civilization is not human-playable: {civilization}")
        if difficulty not in {level.name for level in self.difficulties}:
            raise ValueError(f"Unknown difficulty: {difficulty}")
        self.selected_civilization = civilization
        self.selected_difficulty = difficulty
        return self

    @classmethod
    def load(cls, path: Path, default_path: Path, *, seed: int = 0, encoding: str | None = None) -> "ScenarioDefinition":
        scenario = Scenario.load(path, encoding)
        defaults = scenario if path.resolve() == default_path.resolve() else Scenario.load(default_path, encoding)

        return cls.from_scenarios(path, scenario, defaults, seed=seed)

    @classmethod
    def from_scenarios(cls, path: Path, scenario: Scenario, defaults: Scenario,
                       *, seed: int = 0, include_map: bool = True) -> "ScenarioDefinition":
        def records(section: str) -> list[Record]:
            source = scenario if section in scenario.sections else defaults
            return [Record(data, section, source.encoding) for data in source.sections.get(section, [])]

        eras = len(records("ERAS")) or 4
        civilizations = tuple(Civilization.from_record(record, index, eras) for index, record in enumerate(records("RACE")))
        difficulties = tuple(Difficulty.from_record(record) for record in records("DIFF"))
        if not civilizations or not difficulties:
            raise ValueError("The scenario needs civilization and difficulty rules")
        games = records("GAME")
        if not games:
            raise ValueError("Missing GAME section")
        options = ScenarioOptions.from_record(games[0], len(civilizations))
        slots = tuple(PlayerSlot.from_record(record) for record in records("LEAD"))
        world = WorldMap.from_scenario(scenario) if include_map and scenario.sections.get("TILE") else None
        if world is not None:
            seed = world.seed
        elif maps := scenario.sections.get("WMAP"):
            map_record = Record(maps[0], "WMAP", scenario.encoding)
            seed = map_record.integer(164 + map_record.count(4, 4) * 4)
        fixed = {slot.civilization for slot in slots if slot.civilization >= 0}
        if any(index >= len(civilizations) for index in fixed):
            raise ValueError("LEAD contains an out-of-range civilization")
        available = [index for index in options.allowed_civilizations if index not in fixed]
        Random(seed).shuffle(available)
        pool = iter(available)
        assigned = tuple(slot.civilization if slot.civilization >= 0 else next(pool, -1) for slot in slots)
        human_ids: set[int] = set()
        if slots:
            human_ids = {index for index, slot in zip(assigned, slots) if index > 0 and slot.human_allowed}
        else:
            human_ids = set(options.allowed_civilizations) - {0}
            assigned = options.allowed_civilizations
        playable = tuple(civ for civ in civilizations if civ.index in human_ids)
        if not playable:
            raise ValueError("The scenario has no human-playable civilizations")
        sizes = tuple(WorldSize.from_record(record) for record in records('WSIZ'))
        characteristics = scenario.sections.get('WCHR', [])
        selected_size = None
        if sizes and characteristics:
            size_index = Record(characteristics[0], 'WCHR', scenario.encoding).integer(52)
            if not 0 <= size_index < len(sizes):
                raise ValueError('WCHR refers to an invalid world size')
            selected_size = sizes[size_index]
        return cls(path, scenario, defaults, civilizations, difficulties, slots, options, assigned, playable, seed,
                   world,
                   RuleCatalog.from_scenarios(scenario, defaults), world_size=selected_size)
