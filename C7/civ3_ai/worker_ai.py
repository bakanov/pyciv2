"""Worker destination selection, improvement scoring, and persistent routes.

Known strategic and luxury resources are handled first. Legal improvements are
scored from their actual terrain-yield changes, government penalties, network
value, and worker duration. Execution may work en route, preserves unfinished
paths across turns, and delegates every terrain mutation to worker rules.
"""
from dataclasses import dataclass, replace
from random import Random

from .movement import repair_path
from openciv3.game_state import GameState
from strategy.grid_geometry import distance
from openciv3.hydrology import Hydrology, is_water, river_edges
from openciv3.pathfinding import EPSILON, UnitPath, find_path
from openciv3.rules import ResourceKind, WorkerScore
from openciv3.trade_network import TradeNetwork
from openciv3.unit_movement import MoveResult, MoveStatus, move_unit_state
from openciv3.units import Unit
from openciv3.worker_jobs import JobCompletion, assign_worker_job_state
from openciv3.worker_rules import can_work, improvement_for, improvement_yield, order_key
from openciv3.world import Overlay, Tile
from openciv3.yields import tile_assignment_score, tile_yield

DEFAULT_SCORES = {
    'ClearWetlands': WorkerScore.CLEAR_WETLANDS,
    'BuildRailroad': WorkerScore.RAILROAD,
    'ClearForest': WorkerScore.CLEAR_FOREST,
    'Irrigate': WorkerScore.YIELD_IMPROVEMENT,
    'BuildMine': WorkerScore.YIELD_IMPROVEMENT,
    'BuildRoad': WorkerScore.ROAD,
    'BuildCobblestoneRoad': WorkerScore.ROAD,
}


@dataclass(frozen=True)
class WorkerPlan:
    path: UnitPath
    job: int


@dataclass(frozen=True)
class WorkerStep:
    plan: WorkerPlan | None
    movement: MoveResult | None = None
    started_job: int | None = None
    completion: JobCompletion | None = None
    unit: Unit | None = None
    game: GameState | None = None


def important_resource(game: GameState, owner: int, tile: Tile) -> bool:
    if tile.resource < 0:
        return False
    resource = game.scenario.rules.resources[tile.resource]
    return resource.kind in (ResourceKind.LUXURY, ResourceKind.STRATEGIC) and (
        resource.prerequisite < 0 or resource.prerequisite in game.players[owner].known_technologies)


def improvement_score(game: GameState, owner: int, tile: Tile, job: int, *, for_village: bool = False) -> int:
    rules = game.scenario.rules
    worker_job = rules.worker_jobs[job]
    key = order_key(worker_job)
    score = worker_job.ai_score or DEFAULT_SCORES.get(key, WorkerScore.DEFAULT)
    if score is WorkerScore.DEFAULT:
        return 0
    if score is WorkerScore.CLEAR_WETLANDS:
        return 3
    if score is WorkerScore.RAILROAD:
        return 10
    if score is WorkerScore.CLEAR_FOREST:
        return 0 if (tile.x, tile.y) in game.cleared_forests else 2
    penalty = rules.governments[game.players[owner].government].tile_penalty
    terrain = rules.terrains[tile.overlay_terrain]
    improvement = improvement_for(worker_job)
    if penalty and (tile.overlay_terrain, improvement) in ((2, Overlay.IRRIGATION), (1, Overlay.MINE)):
        return 0
    value = improvement_yield(terrain, improvement)
    resource_bonus = 20 if score is WorkerScore.ROAD and important_resource(game, owner, tile) else 0
    if improvement == Overlay.COBBLESTONE_ROAD:
        merchant = game.harbor_trade is not None and owner in game.harbor_trade.merchants
        neighbors = sum(bool(t.overlays & (Overlay.ROAD | Overlay.COBBLESTONE_ROAD | Overlay.RAILROAD))
                        for t in game.world.neighbors(tile))
        return (3 if merchant else 1) + min(3, neighbors) + resource_bonus + (
            0 if tile.overlays & Overlay.ROAD else value.commerce)
    return value.food * 5 + (0 if for_village else value.shields * 3) + value.commerce + resource_bonus


def choose_improvement(game: GameState, unit: Unit, tile: Tile, *,
                       network: TradeNetwork | None = None, hydro: Hydrology | None = None) -> int | None:
    if is_water(tile):
        return None
    rules = game.scenario.rules
    available = [index for index in range(len(rules.worker_jobs)) if can_work(game, unit, index, tile, network=network, hydro=hydro)]
    claim = game.ownership.get((tile.x, tile.y))
    city = next((candidate for candidate in game.cities if candidate.id == claim and candidate.owner == unit.owner), None)
    if city is None:
        route_jobs = [index for index in available
                      if improvement_for(rules.worker_jobs[index]) in (Overlay.ROAD, Overlay.COBBLESTONE_ROAD)]
        return min(route_jobs, key=lambda index: rules.worker_jobs[index].turns_to_complete) if route_jobs else None
    village = game.uses_village_economy(city)
    scored = [(improvement_score(game, unit.owner, tile, index, for_village=village), index) for index in available]
    positive = [(score, index) for score, index in scored if score > 0]
    return max(positive, key=lambda choice: (choice[0], -rules.worker_jobs[choice[1]].turns_to_complete))[1] if positive else None


def plan_worker(game: GameState, unit: Unit) -> WorkerPlan | None:
    origin = game.world.tile_at(unit.x, unit.y)
    if origin is None:
        raise ValueError('Worker is outside the map')
    cities = [city for city in game.cities if city.owner == unit.owner]
    if not cities:
        return None
    city_ids = {city.id for city in cities}
    high = {resident.tile_worked for city in cities for resident in city.residents if resident.tile_worked is not None}
    low: set[tuple[int, int]] = set()
    for tile in game.world.tiles:
        point = (tile.x, tile.y)
        if game.ownership.get(point) not in city_ids:
            continue
        if important_resource(game, unit.owner, tile):
            high.add(point)
        else:
            low.add(point)
    network, hydro = TradeNetwork(game, owner=unit.owner), Hydrology.from_world(game.world)
    player = game.players[unit.owner]
    if game.harbor_trade is not None:
        from openciv3.harbor_routes import active_trade_buildings
        route_jobs = [i for i, job in enumerate(game.scenario.rules.worker_jobs)
                      if improvement_for(job) in (Overlay.RAILROAD, Overlay.COBBLESTONE_ROAD)
                      and (job.prerequisite < 0 or job.prerequisite in player.known_technologies)]
        if route_jobs:
            approaches = {point: tile for city in cities if any(active_trade_buildings(game, city))
                          for center in (game.world.tile_at(city.x, city.y),) if center is not None
                          for tile in game.world.neighbors(center) if not is_water(tile)
                          for point in ((tile.x, tile.y),)
                          if tile.overlays & (Overlay.ROAD | Overlay.COBBLESTONE_ROAD)
                          and game.ownership.get(point) in city_ids}
            ordered = sorted(approaches.values(), key=lambda tile: (
                distance(game.world, origin, tile), tile.y, tile.x))
            for tile in ordered:
                # Upgrade a live market approach before sending the worker farther afield.
                for job_id in sorted(route_jobs, key=lambda i: improvement_for(game.scenario.rules.worker_jobs[i]) != Overlay.RAILROAD):
                    if can_work(game, unit, job_id, tile, network=network, hydro=hydro):
                        path = find_path(game, unit, tile)
                        if path.reachable:
                            return WorkerPlan(path, job_id)
    def priority(tile: Tile) -> tuple[int, float]:
        value = tile_yield(tile, player, game.scenario.civilizations[unit.owner], game.scenario.rules,
                           river=bool(river_edges(game.world, tile)))
        score = tile_assignment_score(value, game.scenario.rules.food_per_citizen)
        return distance(game.world, origin, tile), -score
    for points in (high, low):
        for tile in sorted((tile for tile in game.world.tiles if (tile.x, tile.y) in points), key=priority):
            job = choose_improvement(game, unit, tile, network=network, hydro=hydro)
            if job is not None:
                path = find_path(game, unit, tile)
                if path.reachable:
                    return WorkerPlan(path, job)
    return None


def advance_worker_plan(game: GameState, unit: Unit, plan: WorkerPlan, *,
                        rng: Random | None) -> WorkerStep:
    if not any(other.id == unit.id for other in game.units):
        return WorkerStep(None)
    if unit.movement_remaining <= EPSILON:
        return WorkerStep(plan)
    tile = game.world.tile_at(unit.x, unit.y)
    assert tile is not None
    at_target = (tile.x, tile.y) == plan.path.destination
    job = plan.job if at_target else choose_improvement(game, unit, tile)
    if job is not None:
        if not can_work(game, unit, job):
            return WorkerStep(None)
        game, unit, completion = assign_worker_job_state(game, unit, job)
        return WorkerStep(plan, started_job=job, completion=completion, unit=unit, game=game)
    path = repair_path(game, unit, plan.path)
    if path is None:
        return WorkerStep(None)
    point = path.steps[0]
    game, unit, movement = move_unit_state(game, unit, game.world.tile_at(*point), rng=rng)
    if movement.status == MoveStatus.EXHAUSTED:
        return WorkerStep(replace(plan, path=path), movement, unit=unit, game=game)
    if movement.status != MoveStatus.MOVED or movement.combat is not None:
        return WorkerStep(None, movement, unit=unit, game=game)
    return WorkerStep(replace(plan, path=replace(path, steps=path.steps[1:])), movement, unit=unit, game=game)
