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
    CAPITALIZATION = 1 << 19
    ALLOWS_WATER_TRADE = 1 << 20
    ALLOWS_AIR_TRADE = 1 << 21
    REDUCES_WAR_WEARINESS = 1 << 22
    INCREASES_SHIELDS_IN_WATER = 1 << 23
    INCREASES_FOOD_IN_WATER = 1 << 24
    INCREASES_TRADE_IN_WATER = 1 << 25
    CHARM_BARRIER = 1 << 26
    STEALTH_ATTACK_BARRIER = 1 << 27
    ACTS_AS_GENERAL_TELEPAD = 1 << 28
    DOUBLES_SACRIFICE = 1 << 29
    CAN_BUILD_UNITS = 1 << 30
    GOODS_MUST_BE_IN_CITY_RADIUS = 1 << 31
    COASTAL_INSTALLATION = 1 << 32
    MILITARISTIC = 1 << 33
    WONDER = 1 << 34
    SMALL_WONDER = 1 << 35
    CONTINENTAL_MOOD_EFFECTS = 1 << 36
    SCIENTIFIC = 1 << 37
    COMMERCIAL = 1 << 38
    EXPANSIONIST = 1 << 39
    RELIGIOUS = 1 << 40
    INDUSTRIOUS = 1 << 41
    AGRICULTURAL = 1 << 42
    SEAFARING = 1 << 43
    INCREASES_LEADER_CHANCE = 1 << 64
    ALLOWS_BUILD_ARMY = 1 << 65
    ALLOWS_LARGER_ARMIES = 1 << 66
    TREASURY_EARNS_INTEREST = 1 << 67
    BUILD_SPACESHIP_PARTS = 1 << 68
    FORBIDDEN_PALACE = 1 << 69
    DECREASES_MISSILE_SUCCESS = 1 << 70
    ALLOWS_SPY_MISSIONS = 1 << 71
    ALLOWS_ENEMY_TERRITORY_HEALING = 1 << 72
    REQUIRES_VICTORIOUS_ARMY = 1 << 74
    REQUIRES_ELITE_SHIP = 1 << 75
    SAFE_SEA_TRAVEL = 1 << 96
    GAIN_ANY_TECH_KNOWN_BY_TWO_CIVS = 1 << 97
    DOUBLE_COMBAT_VS_BARBARIANS = 1 << 98
    INCREASED_SHIP_MOVEMENT = 1 << 99
    DOUBLES_RESEARCH_OUTPUT = 1 << 100
    INCREASED_TRADE = 1 << 101
    CHEAPER_UPGRADES = 1 << 102
    PAYS_TRADE_MAINTENANCE = 1 << 103
    ALLOWS_NUCLEAR_WEAPONS = 1 << 104
    DOUBLE_CITY_GROWTH = 1 << 105
    TWO_FREE_ADVANCES = 1 << 106
    REDUCED_WAR_WEARINESS = 1 << 107
    DOUBLE_CITY_DEFENSES = 1 << 108
    ALLOW_DIPLOMATIC_VICTORY = 1 << 109
    PLUS_TWO_SHIP_MOVEMENT = 1 << 110
    INCREASED_ARMY_VALUE = 1 << 112
    TOURIST_ATTRACTION = 1 << 113
    TOWNS_ONLY = 1 << 128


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
            effects=BuildingEffect(int.from_bytes(record.bytes(236, 16), "little")),
            number_of_armies_required=record.integer(252), flavors=record.integer(256),
            unit_produced=record.integer(264), unit_frequency=record.integer(268))
