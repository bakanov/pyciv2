"""Conquests worker order eligibility, work rates, and job duration."""
from .game_state import GameState
from .hydrology import Hydrology, is_water
from .rules import FoliageAction, TechnologyEffect, Terrain, WorkerJob, WorkerValidator, Yield
from .trade_network import TradeNetwork
from .unit_rules import UnitOrder, UnitPrototype, UnitStrategy
from .units import Unit
from .world import IMPROVEMENT_UPGRADES, LAND_ROUTES, ROAD_SURFACES, Overlay, Tile

ORDERS: dict[str, UnitOrder] = {
    'BuildRoad': UnitOrder.BUILD_ROAD, 'BuildCobblestoneRoad': UnitOrder.BUILD_ROAD,
    'BuildRailroad': UnitOrder.BUILD_RAILROAD,
    'BuildMine': UnitOrder.BUILD_MINE, 'Irrigate': UnitOrder.IRRIGATE,
    'BuildFortress': UnitOrder.BUILD_FORTRESS, 'BuildBarricade': UnitOrder.BUILD_BARRICADE,
    'ClearForest': UnitOrder.CLEAR_FOREST, 'ClearWetlands': UnitOrder.CLEAR_JUNGLE,
    'PlantForest': UnitOrder.PLANT_FOREST, 'ClearDamage': UnitOrder.CLEAR_POLLUTION,
    'BuildAirfield': UnitOrder.BUILD_AIRFIELD, 'BuildRadarTower': UnitOrder.BUILD_RADAR_TOWER,
    'BuildOutpost': UnitOrder.BUILD_OUTPOST,
}
_ORDER_NAMES: dict[str, str] = {
    **{key.casefold(): key for key in ORDERS},
    'buildbarricades': 'BuildBarricade',
    'clearjungle': 'ClearWetlands',
    'clearpollution': 'ClearDamage',
}
_CIVILOPEDIA_ORDERS = {
    'tfrm_mine': 'BuildMine',
    'tfrm_irrigation': 'Irrigate',
    'tfrm_fortress': 'BuildFortress',
    'tfrm_road': 'BuildRoad',
    'tfrm_railroad': 'BuildRailroad',
    'tfrm_plant_forest': 'PlantForest',
    'tfrm_clear_forest': 'ClearForest',
    'tfrm_clear_jungle': 'ClearWetlands',
    'tfrm_clear_pollution': 'ClearDamage',
    'tfrm_airfield': 'BuildAirfield',
    'tfrm_radar_tower': 'BuildRadarTower',
    'tfrm_outpost': 'BuildOutpost',
    'tfrm_barricades': 'BuildBarricade',
}
WORKER_ORDERS = UnitOrder(sum(set(ORDERS.values())))

INSTALLATIONS = {'BuildAirfield': Overlay.AIRFIELD, 'BuildRadarTower': Overlay.RADAR_TOWER,
                 'BuildOutpost': Overlay.OUTPOST}
INSTALLATION_FLAGS = Overlay.AIRFIELD | Overlay.RADAR_TOWER | Overlay.OUTPOST
IMPROVEMENTS = {'BuildRoad': Overlay.ROAD, 'BuildRailroad': Overlay.RAILROAD,
                'BuildCobblestoneRoad': Overlay.COBBLESTONE_ROAD,
                'BuildMine': Overlay.MINE, 'Irrigate': Overlay.IRRIGATION,
                'BuildFortress': Overlay.FORTRESS, 'BuildBarricade': Overlay.BARRICADE,
                **INSTALLATIONS}
DEFAULT_VALIDATORS: dict[str, tuple[WorkerValidator, ...]] = {
    'BuildMine': (WorkerValidator.MINE,),
    'Irrigate': (WorkerValidator.IRRIGATE,),
    'ClearForest': (WorkerValidator.CLEAR_FOREST,),
    'ClearWetlands': (WorkerValidator.CLEAR_WETLANDS,),
}


WORKER_BUTTONS = {
    'BuildRoad': 'unit_build_road',
    'BuildCobblestoneRoad': 'unit_build_cobblestone_road',
    'BuildRailroad': 'unit_build_railroad',
    'BuildMine': 'unit_build_mine',
    'Irrigate': 'unit_irrigate',
    'ClearForest': 'unit_clear_forest',
    'ClearWetlands': 'unit_clear_wetlands',
    'BuildFortress': 'unit_build_fortress',
    'BuildBarricade': 'unit_build_barricade',
    'PlantForest': 'unit_plant_forest',
    'ClearDamage': 'unit_clear_damage',
    'BuildAirfield': 'unit_build_airfield',
    'BuildRadarTower': 'unit_build_radar_tower',
    'BuildOutpost': 'unit_build_outpost',
}


def order_key(job: WorkerJob) -> str:
    """Resolve the order label or its stable Civ III Civilopedia identifier."""
    label = ''.join(job.order.split())
    return _ORDER_NAMES.get(label.casefold(), _CIVILOPEDIA_ORDERS.get(job.civilopedia_entry.casefold(), label))


def is_worker_prototype(kind: UnitPrototype) -> bool:
    if kind.worker_jobs is not None:
        return len(kind.worker_jobs) > 0
    return bool((kind.strategies & UnitStrategy.TERRAFORM or kind.orders & UnitOrder.AUTOMATE)
                and kind.orders & WORKER_ORDERS)


def improvement_for(job: WorkerJob) -> Overlay:
    return job.improvement if job.improvement is not None else IMPROVEMENTS.get(order_key(job), Overlay(0))


def improvement_layer(improvement: Overlay) -> Overlay:
    for layer in (LAND_ROUTES, Overlay.MINE | Overlay.IRRIGATION,
                  Overlay.FORTRESS | Overlay.BARRICADE, INSTALLATION_FLAGS):
        if improvement & layer:
            return layer
    return improvement


def replaced_improvements(tile: Tile, job: WorkerJob) -> Overlay:
    improvement = improvement_for(job)
    upgraded = ROAD_SURFACES if improvement == Overlay.RAILROAD else IMPROVEMENT_UPGRADES.get(improvement, Overlay(0))
    return tile.overlays & improvement_layer(improvement) & ~(improvement | upgraded)


def improvement_yield(terrain: Terrain, flag: Overlay) -> Yield:
    improvements = terrain.improvements
    if flag in (Overlay.ROAD, Overlay.COBBLESTONE_ROAD):
        return improvements.road
    if flag == Overlay.RAILROAD:
        return improvements.railroad
    if flag == Overlay.MINE:
        return improvements.mine
    if flag == Overlay.IRRIGATION:
        return improvements.irrigation
    return next((value for overlay, value in terrain.extra_improvement_yields if overlay == flag), Yield(0, 0, 0))


def worker_speed(game: GameState, unit: Unit) -> float:
    player = game.players[unit.owner]
    speed = 1.0 if unit.nationality != unit.owner else 2.0
    strength = game.scenario.rules.units[unit.prototype].worker_strength
    if strength > 0:
        speed *= strength
    if 'Industrious' in game.scenario.civilizations[unit.owner].traits:
        speed *= 1.5
    speed *= game.scenario.rules.governments[player.government].worker_rate / 2
    if any(game.scenario.rules.technologies[tech].effects & TechnologyEffect.DOUBLE_WORKER_RATE
           for tech in player.known_technologies):
        speed *= 2
    return speed


def worker_job_cost(game: GameState, tile: Tile, job: WorkerJob) -> int:
    return game.scenario.rules.terrains[tile.overlay_terrain].movement_cost * job.turns_to_complete


def irrigation_access(game: GameState, tile: Tile, hydro: Hydrology | None = None) -> bool:
    hydro = hydro or Hydrology.from_world(game.world)
    if hydro.fresh_access(game.world, tile):
        return True
    cities = {(city.x, city.y) for city in game.cities}
    for neighbor in game.world.neighbors(tile):
        if neighbor.overlays & Overlay.IRRIGATION:
            return True
        if (neighbor.x, neighbor.y) in cities and (hydro.fresh_access(game.world, neighbor) or any(
                other.overlays & Overlay.IRRIGATION for other in game.world.neighbors(neighbor))):
            return True
    return False


def meets_job_requirements(game: GameState, owner: int, tile: Tile, job: WorkerJob,
                           network: TradeNetwork | None = None) -> bool:
    if job.prerequisite >= 0 and job.prerequisite not in game.players[owner].known_technologies:
        return False
    if not job.required_resources:
        return True
    network = network or TradeNetwork(game, owner=owner)
    return all(network.has_trade_access((tile.x, tile.y), owner, resource) for resource in job.required_resources)


def can_work(game: GameState, unit: Unit, job_index: int, tile: Tile | None = None, *,
             network: TradeNetwork | None = None, hydro: Hydrology | None = None) -> bool:
    """Check worker prerequisites, configured validators, and terrain constraints."""
    rules = game.scenario.rules
    if not 0 <= job_index < len(rules.worker_jobs):
        return False
    job = rules.worker_jobs[job_index]
    key = order_key(job)
    order = ORDERS.get(key)
    prototype = rules.units[unit.prototype]
    if unit.transported_by is not None:
        return False
    if prototype.worker_jobs is None:
        if order is None or not prototype.orders & order:
            return False
    elif job_index not in prototype.worker_jobs:
        return False
    if order is None and not (job.effects or job.improvement):
        return False
    tile = tile or game.world.tile_at(unit.x, unit.y)
    if tile is None or any((city.x, city.y) == (tile.x, tile.y) for city in game.cities):
        return False
    if not meets_job_requirements(game, unit.owner, tile, job, network):
        return False
    flags = tile.overlays
    terrain = rules.terrains[tile.overlay_terrain]
    improvement = improvement_for(job)
    validators = job.validators if job.validators is not None else DEFAULT_VALIDATORS.get(key, ())
    for validator in validators:
        if validator is WorkerValidator.MINE and improvement_yield(terrain, improvement).shields <= 0:
            return False
        if validator is WorkerValidator.IRRIGATE and (
                improvement_yield(terrain, improvement).food <= 0 or not irrigation_access(game, tile, hydro)):
            return False
        if validator is WorkerValidator.CLEAR_FOREST and terrain.worker_job != FoliageAction.CLEAR_FOREST:
            return False
        if validator is WorkerValidator.CLEAR_WETLANDS and terrain.worker_job != FoliageAction.CLEAR_WETLANDS:
            return False
    if key == 'ClearDamage' and not flags & (Overlay.POLLUTION | Overlay.CRATERS):
        return False
    if key == 'PlantForest' and (terrain.worker_job != FoliageAction.PLANT_FOREST
                                 or tile.overlay_terrain != tile.base_terrain):
        return False
    if improvement == Overlay.ROAD:
        return not bool(flags & LAND_ROUTES)
    if improvement == Overlay.COBBLESTONE_ROAD:
        return not is_water(tile) and not bool(flags & (Overlay.COBBLESTONE_ROAD | Overlay.RAILROAD))
    if improvement == Overlay.RAILROAD:
        return bool(flags & ROAD_SURFACES) and not bool(flags & Overlay.RAILROAD)
    if improvement == Overlay.FORTRESS:
        return terrain.allow_forts and not bool(flags & (Overlay.FORTRESS | Overlay.BARRICADE))
    if improvement == Overlay.BARRICADE:
        return terrain.allow_forts and bool(flags & Overlay.FORTRESS) and not bool(flags & Overlay.BARRICADE)
    if improvement & INSTALLATION_FLAGS:
        allowed = {Overlay.AIRFIELD: terrain.allow_airfields, Overlay.RADAR_TOWER: terrain.allow_radar_towers,
                   Overlay.OUTPOST: terrain.allow_outposts}
        claim = game.ownership.get((tile.x, tile.y))
        blocked = improvement
        if improvement == Overlay.AIRFIELD:
            blocked |= (INSTALLATION_FLAGS | LAND_ROUTES | Overlay.MINE
                        | Overlay.IRRIGATION | Overlay.FORTRESS | Overlay.BARRICADE)
        return (allowed[improvement] and not bool(flags & blocked)
                and (improvement != Overlay.AIRFIELD or tile.colony < 0)
                and (claim is None or any(city.id == claim and city.owner == unit.owner for city in game.cities)))
    return not bool(flags & improvement)
