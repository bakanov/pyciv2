"""Typed Conquests building costs, requirements, and improvement/wonder effects."""
from dataclasses import dataclass
from enum import IntFlag

from .binary import Record


class BuildingEffect(IntFlag):
    CENTER_OF_EMPIRE = 1 << 0
    VETERAN_GROUND_UNITS = 1 << 1
    PLUS50_PERCENT_RESEARCH = 1 << 2
    PLUS50_PERCENT_LUXURY = 1 << 3
    PLUS50_PERCENT_COMMERCE = 1 << 4
    REMOVES_POPULATION_POLLUTION = 1 << 5
    REDUCES_BUILDING_POLLUTION = 1 << 6
    RESISTANT_TO_BRIBERY = 1 << 7
    REDUCES_CORRUPTION = 1 << 8
    DOUBLES_CITY_GROWTH_RATE = 1 << 9
    INCREASES_LUXURY_TRADE = 1 << 10
    ALLOWS_CITY_SIZE2 = 1 << 11
    ALLOWS_CITY_SIZE3 = 1 << 12
    REPLACES_OTHER_BUILDINGS = 1 << 13
    MUST_BE_NEAR_WATER = 1 << 14
    MUST_BE_NEAR_RIVER = 1 << 15
    CAN_MELTDOWN = 1 << 16
    VETERAN_SEA_UNITS = 1 << 17
    VETERAN_AIR_UNITS = 1 << 18
    ALLOWS_WATER_TRADE = 1 << 19
    ALLOWS_AIR_TRADE = 1 << 20
    REDUCES_WAR_WEARINESS = 1 << 21
    INCREASES_SHIELDS_IN_WATER = 1 << 22
    INCREASES_FOOD_IN_WATER = 1 << 23
    INCREASES_TRADE_IN_WATER = 1 << 24
    GOODS_MUST_BE_IN_CITY_RADIUS = 1 << 25
    COASTAL_INSTALLATION = 1 << 26
    MILITARISTIC = 1 << 27
    WONDER = 1 << 28
    SMALL_WONDER = 1 << 29
    CONTINENTAL_MOOD_EFFECTS = 1 << 30
    SCIENTIFIC = 1 << 31
    COMMERCIAL = 1 << 32
    EXPANSIONIST = 1 << 33
    RELIGIOUS = 1 << 34
    INDUSTRIOUS = 1 << 35
    AGRICULTURAL = 1 << 36
    SEAFARING = 1 << 37
    INCREASES_LEADER_CHANCE = 1 << 38
    ALLOWS_BUILD_ARMY = 1 << 39
    ALLOWS_LARGER_ARMIES = 1 << 40
    TREASURY_EARNS_INTEREST = 1 << 41
    BUILD_SPACESHIP_PARTS = 1 << 42
    FORBIDDEN_PALACE = 1 << 43
    DECREASES_MISSILE_SUCCESS = 1 << 44
    ALLOWS_SPY_MISSIONS = 1 << 45
    ALLOWS_ENEMY_TERRITORY_HEALING = 1 << 46
    REQUIRES_VICTORIOUS_ARMY = 1 << 47
    REQUIRES_ELITE_SHIP = 1 << 48
    SAFE_SEA_TRAVEL = 1 << 49
    GAIN_ANY_TECH_KNOWN_BY_TWO_CIVS = 1 << 50
    DOUBLE_COMBAT_VS_BARBARIANS = 1 << 51
    INCREASED_SHIP_MOVEMENT = 1 << 52
    DOUBLES_RESEARCH_OUTPUT = 1 << 53
    INCREASED_TRADE = 1 << 54
    CHEAPER_UPGRADES = 1 << 55
    PAYS_TRADE_MAINTENANCE = 1 << 56
    ALLOWS_NUCLEAR_WEAPONS = 1 << 57
    DOUBLE_CITY_GROWTH = 1 << 58
    TWO_FREE_ADVANCES = 1 << 59
    REDUCED_WAR_WEARINESS = 1 << 60
    ALLOW_DIPLOMATIC_VICTORY = 1 << 61
    TOWNS_ONLY = 1 << 62
    TOURIST_ATTRACTION = 1 << 63


TRAIT_FLAGS = {'Militaristic': BuildingEffect.MILITARISTIC, 'Commercial': BuildingEffect.COMMERCIAL,
               'Expansionist': BuildingEffect.EXPANSIONIST, 'Scientific': BuildingEffect.SCIENTIFIC,
               'Religious': BuildingEffect.RELIGIOUS, 'Industrious': BuildingEffect.INDUSTRIOUS,
               'Agricultural': BuildingEffect.AGRICULTURAL, 'Seafaring': BuildingEffect.SEAFARING}


# Sparse byte and bit positions in the Conquests record.
_BIQ_EFFECT_FLAGS = (
    (0, 0, BuildingEffect.CENTER_OF_EMPIRE),
    (0, 1, BuildingEffect.VETERAN_GROUND_UNITS),
    (0, 2, BuildingEffect.PLUS50_PERCENT_RESEARCH),
    (0, 3, BuildingEffect.PLUS50_PERCENT_LUXURY),
    (0, 4, BuildingEffect.PLUS50_PERCENT_COMMERCE),
    (0, 5, BuildingEffect.REMOVES_POPULATION_POLLUTION),
    (0, 6, BuildingEffect.REDUCES_BUILDING_POLLUTION),
    (0, 7, BuildingEffect.RESISTANT_TO_BRIBERY),
    (1, 0, BuildingEffect.REDUCES_CORRUPTION),
    (1, 1, BuildingEffect.DOUBLES_CITY_GROWTH_RATE),
    (1, 2, BuildingEffect.INCREASES_LUXURY_TRADE),
    (1, 3, BuildingEffect.ALLOWS_CITY_SIZE2),
    (1, 4, BuildingEffect.ALLOWS_CITY_SIZE3),
    (1, 5, BuildingEffect.REPLACES_OTHER_BUILDINGS),
    (1, 6, BuildingEffect.MUST_BE_NEAR_WATER),
    (1, 7, BuildingEffect.MUST_BE_NEAR_RIVER),
    (2, 0, BuildingEffect.CAN_MELTDOWN),
    (2, 1, BuildingEffect.VETERAN_SEA_UNITS),
    (2, 2, BuildingEffect.VETERAN_AIR_UNITS),
    (2, 4, BuildingEffect.ALLOWS_WATER_TRADE),
    (2, 5, BuildingEffect.ALLOWS_AIR_TRADE),
    (2, 6, BuildingEffect.REDUCES_WAR_WEARINESS),
    (2, 7, BuildingEffect.INCREASES_SHIELDS_IN_WATER),
    (3, 0, BuildingEffect.INCREASES_FOOD_IN_WATER),
    (3, 1, BuildingEffect.INCREASES_TRADE_IN_WATER),
    (3, 7, BuildingEffect.GOODS_MUST_BE_IN_CITY_RADIUS),
    (4, 0, BuildingEffect.COASTAL_INSTALLATION),
    (4, 1, BuildingEffect.MILITARISTIC),
    (4, 2, BuildingEffect.WONDER),
    (4, 3, BuildingEffect.SMALL_WONDER),
    (4, 4, BuildingEffect.CONTINENTAL_MOOD_EFFECTS),
    (4, 5, BuildingEffect.SCIENTIFIC),
    (4, 6, BuildingEffect.COMMERCIAL),
    (4, 7, BuildingEffect.EXPANSIONIST),
    (5, 0, BuildingEffect.RELIGIOUS),
    (5, 1, BuildingEffect.INDUSTRIOUS),
    (5, 2, BuildingEffect.AGRICULTURAL),
    (5, 3, BuildingEffect.SEAFARING),
    (8, 0, BuildingEffect.INCREASES_LEADER_CHANCE),
    (8, 1, BuildingEffect.ALLOWS_BUILD_ARMY),
    (8, 2, BuildingEffect.ALLOWS_LARGER_ARMIES),
    (8, 3, BuildingEffect.TREASURY_EARNS_INTEREST),
    (8, 4, BuildingEffect.BUILD_SPACESHIP_PARTS),
    (8, 5, BuildingEffect.FORBIDDEN_PALACE),
    (8, 6, BuildingEffect.DECREASES_MISSILE_SUCCESS),
    (8, 7, BuildingEffect.ALLOWS_SPY_MISSIONS),
    (9, 0, BuildingEffect.ALLOWS_ENEMY_TERRITORY_HEALING),
    (9, 2, BuildingEffect.REQUIRES_VICTORIOUS_ARMY),
    (9, 3, BuildingEffect.REQUIRES_ELITE_SHIP),
    (12, 0, BuildingEffect.SAFE_SEA_TRAVEL),
    (12, 1, BuildingEffect.GAIN_ANY_TECH_KNOWN_BY_TWO_CIVS),
    (12, 2, BuildingEffect.DOUBLE_COMBAT_VS_BARBARIANS),
    (12, 3, BuildingEffect.INCREASED_SHIP_MOVEMENT),
    (12, 4, BuildingEffect.DOUBLES_RESEARCH_OUTPUT),
    (12, 5, BuildingEffect.INCREASED_TRADE),
    (12, 6, BuildingEffect.CHEAPER_UPGRADES),
    (12, 7, BuildingEffect.PAYS_TRADE_MAINTENANCE),
    (13, 0, BuildingEffect.ALLOWS_NUCLEAR_WEAPONS),
    (13, 1, BuildingEffect.DOUBLE_CITY_GROWTH),
    (13, 2, BuildingEffect.TWO_FREE_ADVANCES),
    (13, 3, BuildingEffect.REDUCED_WAR_WEARINESS),
    (13, 5, BuildingEffect.ALLOW_DIPLOMATIC_VICTORY),
    (14, 1, BuildingEffect.TOURIST_ATTRACTION),
)


TRADE_HARBOR_ENTRY = 'BLDG_Trade_Harbor'


def is_trade_harbor(building: 'Building') -> bool:
    return building.civilopedia_entry.casefold() == TRADE_HARBOR_ENTRY.casefold()


def is_regular_harbor(building: 'Building') -> bool:
    return bool(building.effects & BuildingEffect.ALLOWS_WATER_TRADE) and (
        building.civilopedia_entry.casefold() == 'bldg_harbor' or building.name.casefold() == 'harbor')


def decode_biq_building_effects(record: Record) -> BuildingEffect:
    mask = record.bytes(236, 16)
    result = 0
    for byte, bit, flag in _BIQ_EFFECT_FLAGS:
        if mask[byte] & (1 << bit):
            result |= int(flag)
    return BuildingEffect(result)


def decode_biq_extra_naval_movement(record: Record) -> int:
    flags = record.bytes(236, 16)
    return 2 if flags[13] & (1 << 6) else 0


@dataclass(frozen=True)
class Building:
    description: str
    name: str
    civilopedia_entry: str
    doubles_happiness: int
    gain_in_every_city: int
    gain_in_every_city_on_continent: int
    required_building: int
    cost: int
    culture: int
    bombard_defense: int
    naval_bombard_defense: int
    defense_bonus: int
    naval_defense_bonus: int
    maintenance_cost: int
    content_faces_all_cities: int
    content_faces: int
    unhappy_faces_all_cities: int
    unhappy_faces: int
    number_of_required_buildings: int
    air_power: int
    naval_power: int
    pollution: int
    production: int
    required_government: int
    spaceship_part: int
    required_advance: int
    rendered_obsolete_by: int
    required_resource1: int
    required_resource2: int
    effects: BuildingEffect
    number_of_armies_required: int
    flavors: int
    unit_produced: int
    unit_frequency: int
    commerce_bonus: float | None = None
    research_bonus: float | None = None
    luxury_bonus: float | None = None
    icon_row: int = -1
    production_requirements: BuildingEffect | None = None
    unit_production_effects: BuildingEffect | None = None
    water_yield_effects: BuildingEffect | None = None
    provides_walls: bool | None = None
    population_cost: int = 0
    extra_naval_movement: int = 0

    @property
    def is_wealth_placeholder(self) -> bool:
        return self.civilopedia_entry.casefold() == 'bldg_wealth'

    @property
    def is_wall(self) -> bool:
        return self.bombard_defense > 0 if self.provides_walls is None else self.provides_walls

    @property
    def towns_only(self) -> bool:
        return bool(self.effects & BuildingEffect.TOWNS_ONLY) or (
            self.provides_walls is None and self.bombard_defense > 0)

    @classmethod
    def from_record(cls, record: Record) -> "Building":
        return cls(
            description=record.text(4, 64), name=record.text(68, 32), civilopedia_entry=record.text(100, 32),
            doubles_happiness=record.integer(132),
            gain_in_every_city=record.integer(136),
            gain_in_every_city_on_continent=record.integer(140),
            required_building=record.integer(144),
            cost=record.integer(148),
            culture=record.integer(152),
            bombard_defense=record.integer(156),
            naval_bombard_defense=record.integer(160),
            defense_bonus=record.integer(164),
            naval_defense_bonus=record.integer(168),
            maintenance_cost=record.integer(172),
            content_faces_all_cities=record.integer(176),
            content_faces=record.integer(180),
            unhappy_faces_all_cities=record.integer(184),
            unhappy_faces=record.integer(188),
            number_of_required_buildings=record.integer(192),
            air_power=record.integer(196),
            naval_power=record.integer(200),
            pollution=record.integer(204),
            production=record.integer(208),
            required_government=record.integer(212),
            spaceship_part=record.integer(216),
            required_advance=record.integer(220),
            rendered_obsolete_by=record.integer(224),
            required_resource1=record.integer(228),
            required_resource2=record.integer(232),
            effects=decode_biq_building_effects(record),
            number_of_armies_required=record.integer(252), flavors=record.integer(256),
            unit_produced=record.integer(264), unit_frequency=record.integer(268),
            extra_naval_movement=decode_biq_extra_naval_movement(record))
