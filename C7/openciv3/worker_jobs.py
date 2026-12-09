"""Worker assignments, cooperative work, and configured terrain effects."""
from dataclasses import dataclass, replace
from math import ceil

from .building_rules import BuildingEffect as E
from .game_state import GameState
from .world_grid import within_rank
from .production_cost import city_building_cost, city_unit_cost
from .rules import WorkerEffect
from .unit_animation import queue_unit_sound_state, worker_animation
from .unit_lifecycle import remove_unit_state
from .units import Unit
from .visibility import update_visibility
from .worker_rules import INSTALLATION_FLAGS, can_work, improvement_for, improvement_layer, meets_job_requirements, order_key, worker_job_cost, worker_speed
from .world import LAND_ROUTES, ROAD_SURFACES, Overlay, Tile
from .world_vegetation import FOREST

DEFAULT_EFFECTS: dict[str, tuple[WorkerEffect, ...]] = {
    'ClearForest': (WorkerEffect.CLEAR_FOREST,),
    'ClearWetlands': (WorkerEffect.CLEAR_WETLANDS,),
}


@dataclass(frozen=True)
class JobCompletion:
    job: int
    point: tuple[int, int]
    workers: tuple[int, ...]
    shield_city: int | None = None
    shields: int = 0


def cancel_worker_job(unit: Unit) -> None:
    unit.worker_job = None
    unit.worker_progress = 0.0


def _workers(game: GameState, unit: Unit, job: int) -> list[Unit]:
    return [other for other in game.units if other.worker_job == job and (other.x, other.y) == (unit.x, unit.y)]


def turns_to_finish(game: GameState, unit: Unit, job: int) -> int | None:
    tile = game.world.tile_at(unit.x, unit.y)
    if tile is None:
        raise ValueError('Worker is outside the map')
    workers = _workers(game, unit, job)
    speed = worker_speed(game, unit) + sum(worker_speed(game, other) for other in workers if other.id != unit.id)
    remaining = worker_job_cost(game, tile, game.scenario.rules.worker_jobs[job]) - sum(other.worker_progress for other in workers)
    return max(0, ceil(remaining / speed)) if speed > 0 else None


def assign_worker_job_state(game: GameState, unit: Unit, job: int) -> tuple[GameState, Unit, JobCompletion | None]:
    unit_index = next((index for index, other in enumerate(game.units) if other.id == unit.id), None)
    if unit_index is None or not can_work(game, unit, job):
        raise ValueError('Worker cannot perform this job')
    if unit.worker_job != job:
        unit.worker_progress = 0.0
    unit.worker_job = job
    unit.movement_remaining = 0.0
    unit.fortified = False
    worker_job = game.scenario.rules.worker_jobs[job]
    game.units[unit_index] = unit
    game = queue_unit_sound_state(game, unit, worker_animation(worker_job))
    tile = game.world.tile_at(unit.x, unit.y)
    assert tile is not None
    workers = _workers(game, unit, job)
    pending = 0.0
    for other in workers:
        pending += other.worker_progress + worker_speed(game, other)
    # Match the immediate-completion check used when assigning extra workers.
    if pending == worker_job_cost(game, tile, worker_job):
        game, completion = _complete_state(game, unit, job, tile)
        unit.worker_job = None
        unit.worker_progress = 0.0
        return game, unit, completion
    return game, unit, None


def assign_worker_job(game: GameState, unit: Unit, job: int) -> JobCompletion | None:
    _, _, completion = assign_worker_job_state(game, unit, job)
    return completion


def _forest_shields_state(game: GameState, tile: Tile) -> tuple[GameState, int | None, int]:
    point = (tile.x, tile.y)
    if point in game.cleared_forests:
        return game, None, 0
    cleared = game.cleared_forests
    cleared.add(point)
    game.cleared_forests = cleared
    if point not in game.ownership:
        return game, None, 0
    cities = {(city.x, city.y): city for city in game.cities}
    rules = game.scenario.rules
    for nearby in within_rank(game.world, tile, rules.workable_rank):
        city = cities.get((nearby.x, nearby.y))
        if city is None:
            continue
        cost = 0
        if city.producing_building is not None:
            building = rules.buildings[city.producing_building]
            if building.effects & (E.WONDER | E.SMALL_WONDER):
                continue
            cost = city_building_cost(game, city, building)
        elif city.producing_unit is not None:
            cost = city_unit_cost(game, city, rules.units[city.producing_unit])
        else:
            continue
        award = min(cost - city.shields_stored, rules.global_rules[0].forest_value_in_shields)
        if award > 0:
            city.shields_stored += award
            city_index = next(index for index, candidate in enumerate(game.cities) if candidate.id == city.id)
            game.cities[city_index] = city
            return game, city.id, award
    return game, None, 0


def _forest_shields(game: GameState, tile: Tile) -> tuple[int | None, int]:
    _, city, shields = _forest_shields_state(game, tile)
    return city, shields


def _complete_state(game: GameState, unit: Unit, job: int, tile: Tile) -> tuple[GameState, JobCompletion]:
    worker_job = game.scenario.rules.worker_jobs[job]
    key = order_key(worker_job)
    improvement = improvement_for(worker_job)
    flags = tile.overlays
    terrain = tile.overlay_terrain
    shield_city, shields = None, 0
    effects = worker_job.effects if worker_job.effects is not None else DEFAULT_EFFECTS.get(key, ())
    for effect in effects:
        if effect is WorkerEffect.CLEAR_FOREST:
            forest_state = _forest_shields_state(game, tile)
            game = forest_state[0]
            city = forest_state[1]
            awarded = forest_state[2]
            if city is not None:
                shield_city, shields = city, awarded
        terrain = tile.base_terrain
    if key == 'ClearDamage':
        flags &= ~(Overlay.POLLUTION | Overlay.CRATERS)
    elif key == 'PlantForest':
        terrain = FOREST
    if improvement:
        flags = (flags & ~improvement_layer(improvement)) | improvement
    updated = replace(tile, overlays=flags, overlay_terrain=terrain,
                      installation_owner=unit.owner if improvement & INSTALLATION_FLAGS else tile.installation_owner)
    game.world = replace(game.world, tiles=tuple(updated if other == tile else other for other in game.world.tiles))
    if improvement & LAND_ROUTES:
        cities = {(city.x, city.y): city.owner for city in game.cities}
        center = next((neighbor for neighbor in game.world.neighbors(updated)
                       if (neighbor.x, neighbor.y) in cities), None)
        if center is not None:
            route = center.overlays & LAND_ROUTES
            if improvement == Overlay.RAILROAD:
                can_extend = bool(route & ROAD_SURFACES) and not route & Overlay.RAILROAD
            elif improvement == Overlay.COBBLESTONE_ROAD:
                can_extend = route in (Overlay(0), Overlay.ROAD)
            else:
                can_extend = not route
            owner = cities[(center.x, center.y)]
            if can_extend and meets_job_requirements(game, owner, center, worker_job):
                connected = replace(center, overlays=(center.overlays & ~route) | improvement)
                game.world = replace(game.world, tiles=tuple(
                    connected if (other.x, other.y) == (center.x, center.y) else other for other in game.world.tiles))
    game.scenario.world = game.world
    workers = _workers(game, unit, job)
    completed_ids = {worker.id for worker in workers}
    for index, other in enumerate(game.units):
        if other.id in completed_ids:
            other.worker_job = None
            other.worker_progress = 0.0
            game.units[index] = other
    if improvement & INSTALLATION_FLAGS:
        game, _ = remove_unit_state(game, unit)
    else:
        game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules, game.ownership, game.visibility)
    return game, JobCompletion(job, (tile.x, tile.y), tuple(other.id for other in workers), shield_city, shields)


def _complete(game: GameState, unit: Unit, job: int, tile: Tile) -> JobCompletion:
    _, completion = _complete_state(game, unit, job, tile)
    return completion


def advance_worker_game_state(game: GameState, unit: Unit) -> tuple[GameState, Unit, JobCompletion | None]:
    """Contribute once at this unit's end-of-turn phase."""
    if unit.worker_job is None:
        return game, unit, None
    job = unit.worker_job
    index = next((index for index, other in enumerate(game.units) if other.id == unit.id), None)
    if not can_work(game, unit, job):
        unit.worker_job = None
        unit.worker_progress = 0.0
        if index is not None:
            game.units[index] = unit
        return game, unit, None
    tile = game.world.tile_at(unit.x, unit.y)
    assert tile is not None
    unit.worker_progress += worker_speed(game, unit)
    unit.movement_remaining = 0.0
    if index is not None:
        game.units[index] = unit
    progress = 0.0
    for other in _workers(game, unit, job):
        progress += other.worker_progress
    if int(progress) >= worker_job_cost(game, tile, game.scenario.rules.worker_jobs[job]):
        game, completion = _complete_state(game, unit, job, tile)
        unit.worker_job = None
        unit.worker_progress = 0.0
        return game, unit, completion
    return game, unit, None


def advance_worker_state(game: GameState, unit: Unit) -> tuple[Unit, JobCompletion | None]:
    _, unit, completion = advance_worker_game_state(game, unit)
    return unit, completion


def advance_worker(game: GameState, unit: Unit) -> JobCompletion | None:
    _, completion = advance_worker_state(game, unit)
    return completion
