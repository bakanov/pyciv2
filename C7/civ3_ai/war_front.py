"""Reallocate land forces and scout the front when a campaign begins."""
from collections import Counter

from openciv3.diplomacy_actions import experimental_war_age
from openciv3.game_state import GameState
from openciv3.hydrology import is_water
from openciv3.pathfinding import find_paths
from openciv3.treasure import is_treasure
from openciv3.unit_entry import can_defend_on_land
from openciv3.unit_rules import UnitAbility, UnitDomain
from openciv3.units import Unit
from strategy.grid_geometry import distance

from .explorer_ai import ExplorationPlan
from .leader_personality import LeaderPersonality
from .war_strategy import military_prototype


def land_soldier(game: GameState, unit: Unit) -> bool:
    kind = game.scenario.rules.units[unit.prototype]
    return (unit.transported_by is None and unit.escorting is None and unit.worker_job is None
            and kind.domain == UnitDomain.LAND and not kind.abilities & (UnitAbility.IMMOBILE | UnitAbility.KING)
            and military_prototype(kind) and not is_treasure(game, unit))


def siege_targets(game: GameState, unit: Unit, personality: LeaderPersonality) -> frozenset[tuple[int, int]] | None:
    """Keep isolated raiders from attempting to sack the rival's only known city."""
    origin = game.world.tile_at(unit.x, unit.y)
    if origin is None:
        return None
    known = game.visibility[unit.owner].known
    discovered = [city for city in game.cities if (city.x, city.y) in known]
    counts = Counter(city.owner for city in discovered)
    capitals = [city for city in discovered if city.capital and counts[city.owner] == 1
                and game.diplomacy.at_war(unit.owner, city.owner)]
    if not capitals:
        return None
    blocked = set()
    roster = [other for other in game.units if other.owner == unit.owner and not other.fortified
              and land_soldier(game, other) and game.scenario.rules.units[other.prototype].attack > 0]
    required = 3 if personality.cowardice > 0.7 else 2
    for city in capitals:
        point = city.x, city.y
        target = game.world.tile_at(*point)
        if target is None or target.continent != origin.continent:
            continue
        age = experimental_war_age(game, unit.owner, city.owner)
        army = sum(distance(game.world, other, target) <= 3 for other in roster)
        breakthrough = age >= 8 and game.scenario.rules.units[unit.prototype].attack >= city.size + 3
        exposed = age >= 6 and point in game.visibility[unit.owner].visible and not any(
            other.owner == city.owner and (other.x, other.y) == point and can_defend_on_land(game, other)
            for other in game.units)
        if age < 4 or (army < required and not (breakthrough or exposed)):
            blocked.add(point)
    if not blocked:
        return None
    occupied = {(city.x, city.y) for city in game.cities} | {(other.x, other.y) for other in game.units}
    return frozenset(occupied - blocked)


def scout_front(game: GameState, unit: Unit, enemies: frozenset[int], limit: int) -> ExplorationPlan | None:
    """Uncover positions adjacent to a border the army has already found."""
    origin = game.world.tile_at(unit.x, unit.y)
    if origin is None or game.scenario.rules.units[unit.prototype].attack <= 0:
        return None
    knowledge = game.visibility[unit.owner]
    reservations = set(knowledge.exploration_targets.values())
    hostile_cities = {city.id for city in game.cities if city.owner in enemies}
    frontier = set()
    for point in knowledge.known:
        if game.ownership.get(point) not in hostile_cities:
            continue
        tile = game.world.tile_at(*point)
        if tile is None or tile.continent != origin.continent or distance(game.world, origin, tile) > limit:
            continue
        for neighbor in game.world.neighbors(tile):
            position = (neighbor.x, neighbor.y)
            if position not in knowledge.known and position not in reservations and not is_water(neighbor):
                frontier.add(neighbor)
    candidates = sorted(frontier, key=lambda tile: (distance(game.world, origin, tile), tile.y, tile.x))[:8]
    for path in find_paths(game, unit, candidates):
        if path.reachable and 0 < len(path.steps) <= limit:
            knowledge.exploration_targets[unit.id] = path.destination
            game.visibility[unit.owner] = knowledge
            return ExplorationPlan(path, 0)
    return None

