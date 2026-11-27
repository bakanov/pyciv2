"""Worker assignments, cooperative work, and configured terrain effects."""
from dataclasses import dataclass, replace
from math import ceil

from .building_rules import BuildingEffect as E
from .game_state import GameState
from strategy.grid import within_rank
from .production_cost import unit_cost, city_building_cost
from .rules import WorkerEffect
from .unit_lifecycle import remove_unit
from .units import Unit
from .visibility import update_visibility
from .worker_rules import INSTALLATION_FLAGS, can_work, improvement_for, meets_job_requirements, order_key, worker_job_cost, worker_speed
from .world import Overlay, Tile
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


def assign_worker_job(game: GameState, unit: Unit, job: int) -> JobCompletion | None:
    if not any(other.id == unit.id for other in game.units) or not can_work(game, unit, job):
        raise ValueError('Worker cannot perform this job')
    if unit.worker_job != job:
        unit.worker_progress = 0.0
    unit.worker_job = job
    unit.movement_remaining = 0.0
    unit.fortified = False
    tile = game.world.tile_at(unit.x, unit.y)
    assert tile is not None
    workers = _workers(game, unit, job)
    pending = sum(other.worker_progress + worker_speed(game, other) for other in workers)
    # Match the immediate-completion check used when assigning extra workers.
    if pending == worker_job_cost(game, tile, game.scenario.rules.worker_jobs[job]):
        return _complete(game, unit, job, tile)
    return None


def _forest_shields(game: GameState, tile: Tile) -> tuple[int | None, int]:
    point = (tile.x, tile.y)
    if point in game.cleared_forests:
        return None, 0
    game.cleared_forests.add(point)
    if point not in game.ownership:
        return None, 0
    cities = {(city.x, city.y): city for city in game.cities}
    rules = game.scenario.rules
    for nearby in within_rank(game.world, tile, rules.workable_rank):
        city = cities.get((nearby.x, nearby.y))
        if city is None:
            continue
        player = game.players[city.owner]
        difficulty = game.scenario.difficulties[game.difficulty]
        cost = 0
        if city.producing_building is not None:
            building = rules.buildings[city.producing_building]
            if building.effects & (E.WONDER | E.SMALL_WONDER):
                continue
            cost = city_building_cost(game, city, building)
        elif city.producing_unit is not None:
            cost = unit_cost(rules.units[city.producing_unit], player.human, difficulty)
        else:
            continue
        award = min(cost - city.shields_stored, rules.global_rules[0].forest_value_in_shields)
        if award > 0:
            city.shields_stored += award
            return city.id, award
    return None, 0


def _complete(game: GameState, unit: Unit, job: int, tile: Tile) -> JobCompletion:
    worker_job = game.scenario.rules.worker_jobs[job]
    key = order_key(worker_job)
    improvement = improvement_for(worker_job)
    flags = tile.overlays
    terrain = tile.overlay_terrain
    shield_city, shields = None, 0
    effects = worker_job.effects if worker_job.effects is not None else DEFAULT_EFFECTS.get(key, ())
    for effect in effects:
        if effect is WorkerEffect.CLEAR_FOREST:
            city, awarded = _forest_shields(game, tile)
            if city is not None:
                shield_city, shields = city, awarded
        terrain = tile.base_terrain
    if key == 'ClearDamage':
        flags &= ~(Overlay.POLLUTION | Overlay.CRATERS)
    elif key == 'PlantForest':
        terrain = FOREST
    if improvement:
        if improvement in (Overlay.ROAD, Overlay.RAILROAD):
            flags &= ~(Overlay.ROAD | Overlay.RAILROAD)
        elif improvement in (Overlay.MINE, Overlay.IRRIGATION):
            flags &= ~(Overlay.MINE | Overlay.IRRIGATION)
        elif improvement & INSTALLATION_FLAGS:
            flags &= ~INSTALLATION_FLAGS
        else:
            flags &= ~(Overlay.FORTRESS | Overlay.BARRICADE)
        flags |= improvement
    updated = replace(tile, overlays=flags, overlay_terrain=terrain,
                      installation_owner=unit.owner if improvement & INSTALLATION_FLAGS else tile.installation_owner)
    game.world = replace(game.world, tiles=tuple(updated if other == tile else other for other in game.world.tiles))
    if improvement in (Overlay.ROAD, Overlay.RAILROAD):
        cities = {(city.x, city.y): city.owner for city in game.cities}
        center = next((neighbor for neighbor in game.world.neighbors(updated)
                       if (neighbor.x, neighbor.y) in cities), None)
        if center is not None:
            route = center.overlays & (Overlay.ROAD | Overlay.RAILROAD)
            can_extend = route == (Overlay.ROAD if improvement == Overlay.RAILROAD else Overlay(0))
            owner = cities[(center.x, center.y)]
            if can_extend and meets_job_requirements(game, owner, center, worker_job):
                connected = replace(center, overlays=(center.overlays & ~route) | improvement)
                game.world = replace(game.world, tiles=tuple(
                    connected if (other.x, other.y) == (center.x, center.y) else other for other in game.world.tiles))
    game.scenario.world = game.world
    workers = _workers(game, unit, job)
    for other in workers:
        cancel_worker_job(other)
    if improvement & INSTALLATION_FLAGS:
        remove_unit(game, unit)
    else:
        game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules, game.ownership, game.visibility)
    return JobCompletion(job, (tile.x, tile.y), tuple(other.id for other in workers), shield_city, shields)


def advance_worker(game: GameState, unit: Unit) -> JobCompletion | None:
    """Contribute once at this unit's end-of-turn phase."""
    if unit.worker_job is None:
        return None
    job = unit.worker_job
    if not can_work(game, unit, job):
        cancel_worker_job(unit)
        return None
    tile = game.world.tile_at(unit.x, unit.y)
    assert tile is not None
    unit.worker_progress += worker_speed(game, unit)
    unit.movement_remaining = 0.0
    if int(sum(other.worker_progress for other in _workers(game, unit, job))) >= worker_job_cost(game, tile, game.scenario.rules.worker_jobs[job]):
        return _complete(game, unit, job, tile)
    return None
