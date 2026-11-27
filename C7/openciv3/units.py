"""Mutable unit state and Conquests scenario unit initialization."""
from collections import deque
from dataclasses import dataclass
from typing import Literal

from .scenario_model import MASS_REGICIDE, REGICIDE_MODES, ScenarioDefinition
from .unit_rules import UnitAbility
from .world import OwnerKind, StartingLocation, resolve_owner
from .unit_missions import SettlerMission


type UnitFacing = Literal['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW']


@dataclass
class Unit:
    id: int
    prototype: int
    owner: int
    nationality: int
    name: str
    x: int
    y: int
    previous_x: int
    previous_y: int
    experience: int
    hit_points: int
    movement_remaining: float
    ai_strategy: int = -1
    action: str = ""
    transported_by: int | None = None
    settler_mission: SettlerMission | None = None
    escorting: int | None = None
    worker_job: int | None = None
    worker_progress: float = 0.0
    fortified: bool = False
    skipped_with_full_movement: bool = False
    defensive_bombards_remaining: int = 0
    defender_destination: tuple[int, int] | None = None
    goto_destination: tuple[int, int] | None = None
    facing_override: UnitFacing | None = None

    @property
    def exploring(self) -> bool:
        return self.action == 'explore'

    @property
    def automating(self) -> bool:
        return self.action == 'automate'


def initialize_units(definition: ScenarioDefinition) -> list[Unit]:
    world = definition.world
    if world is None:
        raise ValueError("Generate a map before initializing units")
    rules = definition.rules
    if len(rules.global_rules) != 1:
        raise ValueError("Unit initialization needs one global rules record")
    units: list[Unit] = []

    def owner(kind: OwnerKind, value: int) -> int | None:
        return resolve_owner(kind, value, definition.assigned_civilizations, len(definition.civilizations))

    def create(civilization: int, prototype: int, experience: int, x: int, y: int,
               name: str = "", ai_strategy: int = -1) -> Unit:
        if not 0 <= prototype < len(rules.units):
            raise ValueError(f"Invalid unit prototype: {prototype}")
        if not 0 <= experience < len(rules.experience_levels):
            raise ValueError(f"Invalid unit experience: {experience}")
        tile = world.tile_at(x, y)
        if tile is None:
            raise ValueError(f"Unit is outside the map: ({x}, {y})")
        unit_type = rules.units[prototype]
        hit_points = rules.experience_levels[experience].base_hit_points + unit_type.hp_bonus
        return Unit(len(units), prototype, civilization, civilization, name or unit_type.name,
                    tile.x, tile.y, tile.x, tile.y, experience, hit_points,
                    float(unit_type.movement), ai_strategy)

    for placed in world.units:
        civilization = owner(placed.owner_kind, placed.owner)
        if civilization is None:
            raise ValueError("Placed unit has no owner")
        prototype = (definition.civilizations[civilization].king_unit
                     if placed.use_civilization_king else placed.prototype)
        units.append(create(civilization, prototype, placed.experience, placed.x, placed.y, placed.name, placed.ai_strategy))

    # An explicitly present empty SLOC section disables fallback starting tiles.
    starts = world.starts if "SLOC" in definition.scenario.sections else tuple(
        StartingLocation(OwnerKind.NONE, -1, tile.x, tile.y) for tile in world.tiles if tile.player_start)
    assigned_starts = {owner(start.owner_kind, start.owner) for start in starts
                       if start.owner_kind in (OwnerKind.CIVILIZATION, OwnerKind.PLAYER_SLOT)}
    available = deque(dict.fromkeys(civ for civ in definition.assigned_civilizations
                                   if civ > 0 and civ not in assigned_starts))
    global_rules = rules.global_rules[0]
    default_experience = global_rules.default_unit_experience
    resolved_starts: dict[int, tuple[int, int]] = {}
    for start in starts:
        if start.owner_kind == OwnerKind.BARBARIAN:
            continue
        civilization = available.popleft() if start.owner_kind == OwnerKind.NONE and available else owner(start.owner_kind, start.owner)
        if civilization is None or civilization == 0:
            continue
        resolved_starts.setdefault(civilization, (start.x, start.y))
        slot_index = next((i for i, value in enumerate(definition.assigned_civilizations) if value == civilization), -1)
        starting_units = definition.slots[slot_index].starting_units if 0 <= slot_index < len(definition.slots) else ()
        if starting_units:
            for count, prototype in starting_units:
                if count < 0:
                    raise ValueError("Negative starting-unit count")
                for _ in range(count):
                    units.append(create(civilization, prototype, default_experience, start.x, start.y))
        else:
            for prototype in (global_rules.start_unit_type1, global_rules.start_unit_type2):
                if prototype >= 0:
                    units.append(create(civilization, prototype, default_experience, start.x, start.y))
    if definition.options.victory_flags & REGICIDE_MODES:
        for civilization in dict.fromkeys(definition.assigned_civilizations):
            if civilization <= 0 or any(unit.owner == civilization and rules.units[unit.prototype].abilities & UnitAbility.KING
                                        for unit in units):
                continue
            point = resolved_starts.get(civilization)
            if point is None:
                point = next(((unit.x, unit.y) for unit in units if unit.owner == civilization), None)
            if point is None:
                point = next(((city.x, city.y) for city in world.cities
                              if owner(city.owner_kind, city.owner) == civilization), None)
            if point is None:
                raise ValueError('A Regicide civilization lacks a king or starting location')
            prototype = definition.civilizations[civilization].king_unit
            if not 0 <= prototype < len(rules.units) or not rules.units[prototype].abilities & UnitAbility.KING:
                raise ValueError('Regicide requires a king prototype for each civilization')
            count = 7 if definition.options.victory_flags & MASS_REGICIDE else 1
            for _ in range(count):
                units.append(create(civilization, prototype, default_experience, point[0], point[1]))
    return units
