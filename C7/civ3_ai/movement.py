"""Validate AI routes and repair blocked first steps."""

from openciv3.game_state import GameState
from openciv3.hydrology import land_strip
from openciv3.naval_risk import hazardous_waters, movement_allowance
from openciv3.pathfinding import EPSILON, UnitPath, find_path, movement_cost
from openciv3.unit_entry import EntryIntent, resolve_entry
from openciv3.unit_rules import UnitDomain, UnitPrototype
from openciv3.units import Unit
from openciv3.world import Tile


def safe_naval_route(game: GameState, unit: Unit, kind: UnitPrototype, path: UnitPath,
                     *, safe_sea: bool, attack_destination: bool = False) -> bool:
    source = game.world.tile_at(unit.x, unit.y)
    assert source is not None
    remaining = unit.movement_remaining
    maximum = movement_allowance(game, unit)
    for point in path.steps:
        if remaining <= EPSILON:
            if hazardous_waters(kind, source, safe_sea=safe_sea):
                return False
            remaining = float(maximum)
        target = game.world.tile_at(*point)
        assert target is not None
        intent = resolve_entry(game, unit, target, respect_fog=False)
        if land_strip(game.world, source, target):
            return False
        if not intent.peaceful:
            if not (attack_destination and point == path.destination and intent == EntryIntent.FIGHT):
                return False
            # A surviving defender can strand the attacking ship on its current tile.
            if hazardous_waters(kind, source, safe_sea=safe_sea):
                return False
        remaining -= movement_cost(game, unit.owner, source, target, prototype=unit.prototype, respect_fog=False)
        source = target
    return not hazardous_waters(kind, source, safe_sea=safe_sea)


def repair_path(game: GameState, unit: Unit, path: UnitPath) -> UnitPath | None:
    """Keep the destination when a blocked or stale first step can be bypassed."""
    world = game.world
    origin = world.tile_at(unit.x, unit.y)
    destination = world.tile_at(*path.destination)
    if origin is None or destination is None or origin == destination:
        return None

    kind = game.scenario.rules.units[unit.prototype]

    def can_step(tile: Tile) -> bool:
        if kind.domain == UnitDomain.SEA and land_strip(world, origin, tile):
            return False
        intent = resolve_entry(game, unit, tile, respect_fog=False)
        return intent.enterable and (tile == destination or intent not in (EntryIntent.FIGHT, EntryIntent.LOAD))

    neighbors = world.neighbors(origin)
    next_tile = world.tile_at(*path.steps[0]) if path.steps else None
    if path.reachable and next_tile is not None and next_tile in neighbors and can_step(next_tile):
        return path

    # A scouting route may have speculated through fog. Exclude only the
    # blocked neighboring tiles discovered at the current position.
    blocked = frozenset((tile.x, tile.y) for tile in neighbors if not can_step(tile))
    replacement = find_path(game, unit, destination, blocked=blocked)
    return replacement if replacement.reachable and replacement.steps else None
