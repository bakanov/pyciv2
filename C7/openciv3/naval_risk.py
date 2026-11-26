"""Shared shipwreck rules for naval movement and end-of-round losses."""
from .building_rules import BuildingEffect
from .game_state import GameState
from .unit_rules import UnitAbility, UnitDomain, UnitPrototype
from .world import Tile

SINKING_FLAGS = UnitAbility.SINK_IN_SEA | UnitAbility.SINK_IN_OCEAN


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
