"""Typed Conquests unit prototypes and their engine capability flags."""
from dataclasses import dataclass
from enum import IntEnum, IntFlag
import struct

from .binary import Record


class UnitDomain(IntEnum):
    LAND = 0
    SEA = 1
    AIR = 2


class UnitAbility(IntFlag):
    WHEELED = 1 << 0
    FOOT_SOLDIER = 1 << 1
    BLITZ = 1 << 2
    CRUISE_MISSILE = 1 << 3
    ALL_TERRAIN_AS_ROADS = 1 << 4
    RADAR = 1 << 5
    AMPHIBIOUS = 1 << 6
    SUBMARINE = 1 << 7
    CAN_CARRY_AIRCRAFT = 1 << 8
    DRAFT = 1 << 9
    IMMOBILE = 1 << 10
    SINK_IN_SEA = 1 << 11
    SINK_IN_OCEAN = 1 << 12
    CAN_CARRY_FOOT_UNITS_ONLY = 1 << 14
    STARTS_GOLDEN_AGE = 1 << 15
    NUCLEAR_WEAPON = 1 << 16
    HIDDEN_NATIONALITY = 1 << 17
    ARMY = 1 << 18
    LEADER = 1 << 19
    ICBM = 1 << 20
    STEALTH = 1 << 21
    CAN_SEE_SUBMARINES = 1 << 22
    TACTICAL_MISSILE = 1 << 23
    CAN_CARRY_TACTICAL_MISSILES = 1 << 24
    RANGED_ATTACK_ANIMATIONS = 1 << 25
    TURN_TO_ATTACK = 1 << 26
    LETHAL_LAND_BOMBARDMENT = 1 << 27
    LETHAL_SEA_BOMBARDMENT = 1 << 28
    KING = 1 << 29
    REQUIRES_ESCORT = 1 << 30


class UnitStrategy(IntFlag):
    OFFENSE = 1 << 0
    DEFENSE = 1 << 1
    ARTILLERY = 1 << 2
    EXPLORE = 1 << 3
    ARMY = 1 << 4
    CRUISE_MISSILE = 1 << 5
    AIR_BOMBARD = 1 << 6
    AIR_DEFENSE = 1 << 7
    NAVAL_POWER = 1 << 8
    AIR_TRANSPORT = 1 << 9
    NAVAL_TRANSPORT = 1 << 10
    NAVAL_CARRIER = 1 << 11
    TERRAFORM = 1 << 12
    SETTLE = 1 << 13
    LEADER = 1 << 14
    TACTICAL_NUKE = 1 << 15
    ICBM = 1 << 16
    NAVAL_MISSILE_TRANSPORT = 1 << 17
    FLAG = 1 << 18
    KING = 1 << 19


class UnitOrder(IntFlag):
    SKIP_TURN = 1 << 0
    WAIT = 1 << 1
    FORTIFY = 1 << 2
    DISBAND = 1 << 3
    GO_TO = 1 << 4
    EXPLORE = 1 << 5
    SENTRY = 1 << 6
    LOAD = 1 << 32
    UNLOAD = 1 << 33
    AIRLIFT = 1 << 34
    PILLAGE = 1 << 35
    BOMBARD = 1 << 36
    AIRDROP = 1 << 37
    BUILD_ARMY = 1 << 38
    FINISH_IMPROVEMENTS = 1 << 39
    UPGRADE_UNIT = 1 << 40
    CAPTURE = 1 << 41
    TELEPAD = 1 << 46
    TELEPORTABLE = 1 << 47
    STEALTH_ATTACK = 1 << 48
    CHARM = 1 << 49
    BUILD_COLONY = 1 << 64
    BUILD_CITY = 1 << 65
    BUILD_ROAD = 1 << 66
    BUILD_RAILROAD = 1 << 67
    BUILD_FORTRESS = 1 << 68
    BUILD_MINE = 1 << 69
    IRRIGATE = 1 << 70
    CLEAR_FOREST = 1 << 71
    CLEAR_JUNGLE = 1 << 72
    PLANT_FOREST = 1 << 73
    CLEAR_POLLUTION = 1 << 74
    AUTOMATE = 1 << 75
    JOIN_CITY = 1 << 76
    BUILD_AIRFIELD = 1 << 77
    BUILD_RADAR_TOWER = 1 << 78
    BUILD_OUTPOST = 1 << 79
    BUILD_BARRICADE = 1 << 80
    BOMBING = 1 << 96
    RECON = 1 << 97
    INTERCEPT = 1 << 98
    REBASE = 1 << 99
    PRECISION_BOMBING = 1 << 100


@dataclass(frozen=True)
class UnitPrototype:
    name: str
    civilopedia_entry: str
    zone_of_control: bool
    bombard_strength: int
    bombard_range: int
    capacity: int
    shield_cost: int
    defense: int
    icon: int
    attack: int
    operational_range: int
    population_cost: int
    rate_of_fire: int
    movement: int
    prerequisite: int
    upgrade_to: int
    required_resources: tuple[int, ...]
    abilities: UnitAbility
    strategies: UnitStrategy
    available_to: tuple[int, ...]
    domain: UnitDomain
    other_strategy: int
    hp_bonus: int
    orders: UnitOrder
    bombard_effects: int
    ignore_movement_cost: tuple[int, ...]
    require_support: bool
    enslave_result: int
    stealth_targets: tuple[int, ...]
    create_craters: bool
    worker_strength: float
    air_defense: int
    animation_name: str = ''
    animation_variants: tuple[tuple[str, str], ...] = ()
    icon_variants: tuple[tuple[str, int], ...] = ()
    upgrade_branches: tuple[int, ...] | None = None
    worker_jobs: frozenset[int] | None = None
    unproducible: bool = False

    @property
    def bombardment_range(self) -> int:
        if self.bombard_strength <= 0:
            return 0
        if self.domain == UnitDomain.AIR and self.orders & UnitOrder.BOMBING:
            return self.operational_range
        return self.bombard_range if self.orders & UnitOrder.BOMBARD else 0

    @property
    def unique_civilization(self) -> int | None:
        """Barbarian availability does not disqualify a unique civilization unit."""
        civilizations = tuple(index for index in self.available_to if index != 0)
        return civilizations[0] if len(civilizations) == 1 else None

    @classmethod
    def from_record(cls, record: Record) -> "UnitPrototype":
        count = record.count(234, 4)
        tail = 238 + 4 * count
        available = int.from_bytes(record.bytes(144, 4), "little")
        movement_flags = record.bytes(192, 14)
        return cls(
            name=record.text(8, 32), civilopedia_entry=record.text(40, 32),
            zone_of_control=record.integer(4) != 0,
            bombard_strength=record.integer(72), bombard_range=record.integer(76),
            capacity=record.integer(80), shield_cost=record.integer(84), defense=record.integer(88),
            icon=record.integer(92), attack=record.integer(96), operational_range=record.integer(100),
            population_cost=record.integer(104), rate_of_fire=record.integer(108), movement=record.integer(112),
            prerequisite=record.integer(116), upgrade_to=record.integer(120),
            required_resources=tuple(value for offset in (124, 128, 132) if (value := record.integer(offset)) >= 0),
            abilities=UnitAbility(int.from_bytes(record.bytes(136, 4), "little")),
            strategies=UnitStrategy(int.from_bytes(record.bytes(140, 4), "little")),
            available_to=tuple(index for index in range(32) if available & (1 << index)),
            domain=UnitDomain(record.integer(156)), other_strategy=record.integer(160), hp_bonus=record.integer(164),
            orders=UnitOrder(int.from_bytes(record.bytes(168, 20), "little")),
            bombard_effects=record.integer(188),
            ignore_movement_cost=tuple(index for index, flag in enumerate(movement_flags) if flag & 1),
            require_support=record.integer(206) != 0, enslave_result=record.integer(226),
            stealth_targets=tuple(record.integer(238 + 4 * i) for i in range(count)),
            create_craters=bool(record.bytes(tail + 8, 1)[0]),
            worker_strength=float(struct.unpack("<f", record.bytes(tail + 9, 4))[0]),
            air_defense=record.integer(tail + 17))
