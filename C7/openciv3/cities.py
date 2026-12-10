"""Mutable cities and residents initialized from fixed-map scenario placements."""
from dataclasses import dataclass, field
from enum import IntEnum

from .building_rules import BuildingEffect
from .rules import RuleCatalog
from .scenario_model import ScenarioDefinition
from .world import resolve_owner
from .inflows import Inflow, WealthRule


CITY_FOUNDING_LIMIT = 5
VILLAGE_POPULATION_LIMIT = 3
VILLAGE_STARTING_BORDER_LEVEL = 2


class CitizenMood(IntEnum):
    HAPPY = 0
    CONTENT = 1
    UNHAPPY = 2


@dataclass
class Resident:
    citizen_type: int
    nationality: int
    city: int
    tile_worked: tuple[int, int] | None = None
    mood: CitizenMood = CitizenMood.HAPPY


@dataclass
class CityBuilding:
    building: int
    built_by: int
    year: int = 0
    total_culture: int = 0
    unit_production_progress: int = 0


@dataclass
class City:
    id: int
    owner: int
    name: str
    x: int
    y: int
    capital: bool
    walls: bool
    level: int
    border_level: int
    auto_name: bool
    producing_unit: int | None
    residents: list[Resident] = field(default_factory=list)
    buildings: list[CityBuilding] = field(default_factory=list)
    culture: dict[int, int] = field(default_factory=dict)
    food_stored: int = 0
    shields_stored: int = 0
    pop_rush_unhappiness_turns: int = 0
    disorder: bool = False
    producing_inflow: Inflow | None = None
    producing_building: int | None = None
    is_village: bool = False

    def select_unit(self, unit: int) -> "City":
        if self.is_village:
            raise ValueError('Villages can only produce Wealth')
        self.producing_unit = unit
        self.producing_building = None
        self.producing_inflow = None
        return self

    def select_building(self, building: int) -> "City":
        if self.is_village:
            raise ValueError('Villages can only produce Wealth')
        self.producing_unit = None
        self.producing_building = building
        self.producing_inflow = None
        return self

    def select_inflow(self, inflow: Inflow | None) -> "City":
        if self.is_village and inflow is not Inflow.WEALTH:
            raise ValueError('Villages can only produce Wealth')
        self.producing_unit = None
        self.producing_building = None
        self.producing_inflow = inflow
        return self

    def validate_production(self, unit_count: int, building_count: int) -> None:
        if ((self.producing_unit is not None and self.producing_building is not None)
                or (self.producing_unit is not None and self.producing_inflow is not None)
                or (self.producing_building is not None and self.producing_inflow is not None)):
            raise ValueError('City cannot produce multiple targets simultaneously')
        if self.producing_unit is not None and not 0 <= self.producing_unit < unit_count:
            raise ValueError('Invalid production unit index')
        if self.producing_building is not None and not 0 <= self.producing_building < building_count:
            raise ValueError('Invalid production building index')
        if self.is_village and self.producing_inflow is not Inflow.WEALTH:
            raise ValueError('Villages can only produce Wealth')

    @property
    def size(self) -> int:
        return len(self.residents)


def starting_city_unit(rules: RuleCatalog) -> int:
    # Authored cities start on Worker production in the original BIQ importer.
    return next((index for index, kind in enumerate(rules.units)
                 if kind.name.casefold() == "worker" or kind.civilopedia_entry.casefold() == "prto_worker"),
                rules.global_rules[0].start_unit_type2)


def initialize_cities(definition: ScenarioDefinition) -> list[City]:
    world = definition.world
    if world is None:
        raise ValueError("Generate a map before initializing cities")
    if not world.cities:
        return []
    rules = definition.rules
    if len(rules.global_rules) != 1:
        raise ValueError("City initialization needs one global rules record")
    default_citizen = next((i for i, citizen in enumerate(rules.citizens) if citizen.default_citizen), None)
    if default_citizen is None:
        raise ValueError("City initialization needs a default citizen type")
    production = starting_city_unit(rules)
    if production >= len(rules.units):
        raise ValueError(f"Invalid initial city production unit: {production}")
    cities: list[City] = []
    occupied: set[tuple[int, int]] = set()
    for index, placed in enumerate(world.cities):
        owner = resolve_owner(placed.owner_kind, placed.owner, definition.assigned_civilizations,
                              len(definition.civilizations))
        if owner is None:
            raise ValueError(f"CITY[{index}] has no owner")
        tile = world.tile_at(placed.x, placed.y)
        if tile is None:
            raise ValueError(f"CITY[{index}] is outside the map")
        if (tile.x, tile.y) in occupied:
            raise ValueError(f"CITY[{index}] overlaps another city")
        occupied.add((tile.x, tile.y))
        if placed.size < 0:
            raise ValueError(f"CITY[{index}] has negative population")
        if any(not 0 <= building < len(rules.buildings) for building in placed.buildings):
            raise ValueError(f"CITY[{index}] has an invalid building")
        city = City(index, owner, placed.name, tile.x, tile.y, placed.palace, placed.walls,
                    placed.level, placed.border_level, placed.auto_name,
                    production if production >= 0 else None,
                    residents=[Resident(default_citizen, owner, index) for _ in range(placed.size)],
                    buildings=[CityBuilding(building, owner) for building in placed.buildings],
                    culture={owner: placed.culture})
        # Tile allocation follows cultural ownership calculation. The BIQ has no
        # resident assignments, so do not fabricate worked tiles at import time.
        cities.append(city)
    restore_biq_wealth(cities, rules)
    return cities


def restore_biq_wealth(cities: list[City], rules: RuleCatalog) -> None:
    """Keep BIQ building indices stable while treating Wealth as an inflow."""
    placeholders = {index for index, building in enumerate(rules.buildings) if building.is_wealth_placeholder}
    if not placeholders:
        return
    inflow = Inflow.WEALTH if rules.global_rules[0].wealth is not WealthRule.UNAVAILABLE else None
    for city in cities:
        if city.producing_building in placeholders:
            city.select_inflow(inflow)
        city.buildings[:] = [item for item in city.buildings if item.building not in placeholders]


def built_great_wonders(cities: list[City], definition: ScenarioDefinition) -> set[int]:
    return {constructed.building for city in cities for constructed in city.buildings
            if definition.rules.buildings[constructed.building].effects & BuildingEffect.WONDER}
