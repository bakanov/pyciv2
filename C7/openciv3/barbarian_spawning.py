"""Existing camp reinforcement rules, independent of barbarian movement AI."""
from math import ceil
from random import Random
from struct import pack, unpack

from .game_state import GameState
from strategy.grid import ring
from .hydrology import Hydrology, is_water
from .unit_rules import UnitDomain
from .units import Unit
from .visibility import update_visibility
from .world import Overlay, Tile


SPAWN_RATES = {-1: 0.0, 0: 0.03, 1: 0.05, 2: 0.08, 3: 0.12}


def select_barbarian_type(game: GameState, camp: Tile, rng: Random) -> int:
    rules = game.scenario.rules.global_rules[0]
    if (rules.barbarian_sea_unit_type >= 0
            and any(is_water(tile) for tile in game.world.neighbors(camp)) and rng.randrange(100) < 20):
        return rules.barbarian_sea_unit_type
    # Preserve implementation: 25% advanced, 75% basic (the old comment disagrees).
    return rules.advanced_barbarian_unit_type if rng.randrange(100) < 25 else rules.basic_barbarian_unit_type


def select_spawn_tile(game: GameState, camp: Tile, prototype: int, hydro: Hydrology) -> Tile | None:
    kind = game.scenario.rules.units[prototype]
    if kind.domain != UnitDomain.SEA:
        return camp
    occupied = {(unit.x, unit.y) for unit in game.units if unit.owner != 0}
    for radius in (1, 2):
        for tile in ring(game.world, camp, radius):
            point = (tile.x, tile.y)
            if tile.base_terrain == 11 and point not in hydro.freshwater and point not in occupied:
                return tile
    return None


def spawn_barbarians(game: GameState, *, rng: Random) -> tuple[Unit, ...]:
    """Reinforce sampled existing camps before advancing the round counter."""
    if game.barbarian_activity not in SPAWN_RATES:
        raise ValueError('Invalid barbarian activity')
    camps = [tile for tile in game.world.tiles if tile.overlays & Overlay.BARBARIAN_CAMP]
    if game.barbarian_activity == -1 or not camps:
        return ()
    rate = float(unpack('<f', pack('<f', SPAWN_RATES[game.barbarian_activity]))[0])
    count = ceil(float(unpack('<f', pack('<f', rate * rng.randrange(len(camps))))[0]))
    rng.shuffle(camps)
    if not count:
        return ()
    rules = game.scenario.rules
    hit_points = rules.global_rules[0].barbarian_spawn_hit_points
    experience = next((index for index, level in enumerate(rules.experience_levels)
                       if level.base_hit_points == hit_points), None)
    if experience is None:
        raise ValueError(f'Barbarian spawning requires a {hit_points}-hit-point experience level')
    hydro = Hydrology.from_world(game.world)
    created: list[Unit] = []
    for camp in camps[:count]:
        prototype = select_barbarian_type(game, camp, rng)
        if not 0 <= prototype < len(rules.units):
            raise ValueError('Invalid barbarian unit prototype')
        tile = select_spawn_tile(game, camp, prototype, hydro)
        if tile is None:
            continue
        kind = rules.units[prototype]
        # Legacy spawning sets base HP directly, without the prototype HP bonus.
        unit = Unit(game.allocate_unit_id(), prototype, 0, 0, kind.name,
                    tile.x, tile.y, tile.x, tile.y, experience, hit_points, float(kind.movement))
        game.units.append(unit)
        created.append(unit)
    if created:
        game.visibility = update_visibility(game.world, game.cities, game.units, rules, game.ownership, game.visibility)
    return tuple(created)
