"""Naval movement bonuses and shipwreck rules."""
from .building_rules import BuildingEffect
from .game_state import GameState
from .unit_rules import UnitAbility, UnitDomain, UnitPrototype
from .units import Unit
from .world import Tile

SINKING_FLAGS = UnitAbility.SINK_IN_SEA | UnitAbility.SINK_IN_OCEAN


def movement_allowance(game: GameState, unit: Unit) -> int:
    rules = game.scenario.rules
    kind = rules.units[unit.prototype]
    movement = kind.movement
    if kind.domain != UnitDomain.SEA or movement <= 0 or kind.abilities & UnitAbility.IMMOBILE:
        return movement

    known = game.players[unit.owner].known_technologies
    wonder_flags = BuildingEffect.WONDER | BuildingEffect.SMALL_WONDER
    for city in game.cities:
        if city.owner != unit.owner:
            continue
        for item in city.buildings:
            building = rules.buildings[item.building]
            if building.effects & wonder_flags and building.rendered_obsolete_by not in known:
                movement += building.extra_naval_movement
                if building.effects & BuildingEffect.INCREASED_SHIP_MOVEMENT:
                    movement += 1
    return movement


def safe_sea_travel(game: GameState, owner: int) -> bool:
    rules = game.scenario.rules
    known = game.players[owner].known_technologies
    return any(
        rules.buildings[building.building].effects & BuildingEffect.SAFE_SEA_TRAVEL
        and rules.buildings[building.building].rendered_obsolete_by not in known
        for city in game.cities if city.owner == owner for building in city.buildings
    )


def hazardous_waters(kind: UnitPrototype, tile: Tile, *, safe_sea: bool) -> bool:
    if kind.domain != UnitDomain.SEA:
        return False
    if tile.base_terrain == 12:
        return not safe_sea and bool(kind.abilities & UnitAbility.SINK_IN_SEA)
    return tile.base_terrain == 13 and bool(kind.abilities & UnitAbility.SINK_IN_OCEAN)
