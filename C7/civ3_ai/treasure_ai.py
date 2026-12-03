"""Move scenario prizes with land escorts and available naval transports."""
from collections.abc import Sequence
from dataclasses import dataclass, replace
from random import Random

from .movement import safe_naval_route
from openciv3.cities import City
from openciv3.game_state import GameState
from openciv3.hydrology import is_water
from openciv3.naval_risk import movement_allowance, safe_sea_travel
from openciv3.pathfinding import EPSILON, UnitPath, find_paths
from openciv3.treasure import can_escort_treasure, deliver_treasure_state, is_treasure, seize_treasure_state
from openciv3.unit_entry import EntryIntent, can_carry, free_capacity, resolve_entry, transported_units
from openciv3.unit_missions import clear_unit_missions_state
from openciv3.unit_movement import (
    MoveResult, MoveStatus, board_transport_state, follow_path_state, move_unit_state, store_moved_unit,
)
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitOrder, UnitPrototype
from openciv3.units import Unit
from openciv3.victory import check_victory_point_limit_state
from openciv3.visibility import update_visibility
from openciv3.world import Tile
from strategy.grid_geometry import distance


@dataclass(frozen=True)
class Landing:
    sailing: UnitPath
    shore: Tile
    inland: UnitPath


def _land_route(game: GameState, escort: Unit, goals: Sequence[Tile]) -> UnitPath | None:
    legal = [tile for tile in goals if (tile.x, tile.y) == (escort.x, escort.y)
             or resolve_entry(game, escort, tile, respect_fog=False).enterable]
    return min((path for path in find_paths(game, escort, legal) if path.reachable),
               key=lambda path: path.cost, default=None)


def _sea_paths(game: GameState, ship: Unit, goals: Sequence[Tile], safe_sea: bool) -> dict[tuple[int, int], UnitPath]:
    kind = game.scenario.rules.units[ship.prototype]
    return {path.destination: path for path in find_paths(game, ship, goals)
            if path.reachable and safe_naval_route(game, ship, kind, path, safe_sea=safe_sea)}


def _best_landing(game: GameState, ship: Unit, escort: Unit, ports: Sequence[Tile],
                  goals: Sequence[Tile], safe_sea: bool) -> Landing | None:
    continents = {tile.continent for tile in goals}
    ports = [port for port in ports if port.continent in continents]
    sailing = _sea_paths(game, ship, ports, safe_sea)
    choices: list[Landing] = []
    for port in ports:
        path = sailing.get((port.x, port.y))
        if path is not None:
            landed = replace(escort, x=port.x, y=port.y, transported_by=None)
            inland = _land_route(game, landed, goals)
            if inland is not None:
                choices.append(Landing(path, port, inland))
    if not choices:
        # Without a friendly destination port, land on a nearby open shore.
        shores = sorted((tile for tile in game.world.tiles if tile.continent in continents and not is_water(tile)
                         and any(is_water(water) for water in game.world.neighbors(tile))),
                        key=lambda tile: min(distance(game.world, tile, goal) for goal in goals))
        for shore in shores[:12]:
            water_tiles = [water for water in game.world.neighbors(shore) if is_water(water)
                           and resolve_entry(game, replace(escort, x=water.x, y=water.y, transported_by=ship.id),
                                             shore, respect_fog=False) is EntryIntent.UNLOAD]
            if not water_tiles:
                continue
            inland = _land_route(game, replace(escort, x=shore.x, y=shore.y, transported_by=None), goals)
            if inland is not None:
                choices.extend(Landing(path, shore, inland) for path in _sea_paths(game, ship, water_tiles, safe_sea).values())
    return min(choices, key=lambda landing: landing.sailing.cost + landing.inland.cost, default=None)


def _travel(game: GameState, unit: Unit, path: UnitPath, moves: list[MoveResult],
            rng: Random) -> tuple[GameState, Unit, list[MoveResult], bool]:
    if path.steps and unit.movement_remaining > EPSILON:
        unit.fortified = False
        game = store_moved_unit(game, unit)
        game, unit, progress = follow_path_state(game, unit, path, rng=rng)
        moves.extend(progress.moves)
        if progress.stopped is not None and progress.stopped not in progress.moves:
            moves.append(progress.stopped)
    return game, unit, moves, unit.hit_points > 0 and (unit.x, unit.y) == path.destination


def _deliver_here(game: GameState, escort: Unit, moves: list[MoveResult]) -> tuple[GameState, list[MoveResult]]:
    game, delivery = deliver_treasure_state(game, escort, transported_units(game, escort))
    if delivery is not None:
        if delivery.points:
            game, victory = check_victory_point_limit_state(game)
            delivery = replace(delivery, victory=victory)
        moves.append(MoveResult(MoveStatus.MOVED, EntryIntent.MOVE_FREELY,
                                treasure_delivery=delivery))
    return game, moves


def _take_land_route(game: GameState, escort: Unit, path: UnitPath, moves: list[MoveResult],
                     rng: Random) -> tuple[GameState, list[MoveResult]]:
    game, escort, moves, arrived = _travel(game, escort, path, moves, rng)
    if arrived and not game.game_over:
        return _deliver_here(game, escort, moves)
    return game, moves


def _take_landing(game: GameState, escort: Unit, ship: Unit, landing: Landing,
                  reports: dict[int, list[MoveResult]], rng: Random,
                  *, safe_sea: bool) -> tuple[GameState, dict[int, list[MoveResult]]]:
    kind = game.scenario.rules.units[ship.prototype]
    if not safe_naval_route(game, ship, kind, landing.sailing, safe_sea=safe_sea):
        return game, reports
    escorts = {unit.transported_by for unit in transported_units(game, ship) if is_treasure(game, unit)}
    game, ship, sailing_moves, arrived = _travel(game, ship, landing.sailing, reports.get(ship.id, []), rng)
    reports[ship.id] = sailing_moves
    if not arrived:
        return game, reports
    shore = landing.shore.x, landing.shore.y
    moves = reports[escort.id]
    escort = next(unit for unit in game.units if unit.id == escort.id)
    if (ship.x, ship.y) == shore:
        for index in range(len(game.units)):
            passenger = game.units[index]
            if passenger.id in escorts and passenger.transported_by == ship.id:
                passenger.transported_by = None
                passenger.fortified = False
                game.units[index] = passenger
        escort = next(unit for unit in game.units if unit.id == escort.id)
        game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                            game.ownership, game.visibility, only_owner=escort.owner)
    else:
        game, escort, step = move_unit_state(game, escort, game.world.tile_at(*shore), rng=rng)
        moves.append(step)
        if step.status != MoveStatus.MOVED:
            reports[escort.id] = moves
            return game, reports
    if not game.game_over:
        game, moves = _take_land_route(game, escort, landing.inland, moves, rng)
    reports[escort.id] = moves
    return game, reports


def _rendezvous(game: GameState, escort: Unit, ports: Sequence[Tile], goals: Sequence[Tile], safe_sea: bool,
                ships: Sequence[Unit]) -> tuple[Unit, UnitPath, UnitPath, Landing] | None:
    kind = game.scenario.rules.units[escort.prototype]
    if not kind.orders & UnitOrder.LOAD or any(not is_treasure(game, unit) for unit in transported_units(game, escort)):
        return None
    paths = {path.destination: path for path in find_paths(game, escort, ports) if path.reachable}
    pickups = [port for port in ports if (port.x, port.y) in paths]
    rendezvous = []
    for ship in ships:
        prototype = game.scenario.rules.units[ship.prototype]
        if (ship.owner != escort.owner or ship.hit_points <= 0 or ship.transported_by is not None
                or not is_treasure_transport(prototype)
                or free_capacity(game, ship) <= 0 or not can_carry(prototype, kind)
                or any(is_treasure(game, unit) for unit in transported_units(game, ship))):
            continue
        for sea_path in _sea_paths(game, ship, pickups, safe_sea).values():
            land_path = paths[sea_path.destination]
            rendezvous.append((land_path.cost + sea_path.cost, ship, land_path, sea_path))
    for _, ship, land_path, sea_path in sorted(rendezvous, key=lambda item: item[0]):
        x, y = sea_path.destination
        docked = replace(ship, x=x, y=y, movement_remaining=float(movement_allowance(game, ship)))
        landing = _best_landing(game, docked, escort, ports, goals, safe_sea)
        if landing is not None:
            return ship, land_path, sea_path, landing
    return None


def is_treasure_transport(kind: UnitPrototype) -> bool:
    return (kind.domain == UnitDomain.SEA and kind.capacity > 0 and kind.movement > 0
            and bool(kind.orders & UnitOrder.UNLOAD) and not kind.abilities & UnitAbility.IMMOBILE)


def _ports_and_goals(game: GameState, owner: int, *, deliver_to_location: bool) -> tuple[list[Tile], list[Tile]]:
    cities = [city for city in game.cities if city.owner == owner and city.size > 0]
    ports = [tile for city in cities if (tile := game.world.tile_at(city.x, city.y)) is not None
             and any(is_water(water) for water in game.world.neighbors(tile))]
    goals = ([tile for tile in game.world.tiles if tile.victory_point] if deliver_to_location else
             [tile for city in cities if city.capital and (tile := game.world.tile_at(city.x, city.y)) is not None])
    return ports, goals


def replacement_treasure_transport(game: GameState, city: City, construction: dict[int, int]) -> int | None:
    """Find a buildable ship that can complete a route the fleet cannot cover."""
    capture = game.scenario.flag_capture_rules
    if not construction or capture is None or game.game_over:
        return None
    owner = city.owner
    prizes = [unit for unit in game.units if unit.owner == owner and unit.hit_points > 0 and is_treasure(game, unit)]
    if not prizes:
        return None
    ports, goals = _ports_and_goals(game, owner, deliver_to_location=capture.deliver_to_location)
    if not goals:
        return None
    rules = game.scenario.rules
    fleet = [replace(unit, movement_remaining=float(movement_allowance(game, unit))) for unit in game.units
             if unit.owner == owner and is_treasure_transport(rules.units[unit.prototype])]

    def prospective_ship(port: City, index: int) -> Unit:
        kind = rules.units[index]
        unit = Unit(-1, index, owner, owner, kind.name, port.x, port.y, port.x, port.y,
                    rules.global_rules[0].default_unit_experience, 1, 0.0)
        unit.movement_remaining = float(movement_allowance(game, unit))
        return unit

    for other in game.cities:
        index = other.producing_unit
        if (other.owner == owner and index is not None and is_treasure_transport(rules.units[index])
                and game.world.tile_at(other.x, other.y) in ports):
            fleet.append(prospective_ship(other, index))
    safe_sea = safe_sea_travel(game, owner)
    units = {unit.id: unit for unit in game.units}
    for prize in prizes:
        source = game.world.tile_at(prize.x, prize.y)
        if source is None or is_water(source):
            continue
        escort: Unit | None = None
        if prize.transported_by is not None:
            escort = units.get(prize.transported_by)
            if escort is None or escort.transported_by is not None:
                continue
        elif capture.capture_any_flag:
            escort = next((replace(unit, x=source.x, y=source.y) for unit in game.units
                           if unit.owner == owner and unit.transported_by is None and unit.escorting is None
                           and can_escort_treasure(game, unit)
                           and rules.units[unit.prototype].orders & UnitOrder.LOAD
                           and not rules.units[unit.prototype].abilities & UnitAbility.KING
                           and _land_route(game, unit, (source,)) is not None), None)
        else:
            continue
        if escort is None or _land_route(game, escort, goals) is not None:
            continue
        if _rendezvous(game, escort, ports, goals, safe_sea, fleet) is not None:
            continue
        choices = []
        for index, turns in construction.items():
            ship = prospective_ship(city, index)
            trip = _rendezvous(game, escort, ports, goals, safe_sea, (ship,))
            if trip is not None:
                _, approach, pickup, landing = trip
                choices.append((turns + approach.cost + pickup.cost + landing.sailing.cost + landing.inland.cost, index))
        if choices:
            return min(choices, key=lambda choice: (choice[0], choice[1]))[1]
    return None


def move_treasure_escorts(game: GameState, owner: int, rng: Random) -> dict[int, list[MoveResult]]:
    _, reports = move_treasure_escorts_state(game, owner, rng)
    return reports


def move_treasure_escorts_state(
    game: GameState, owner: int, rng: Random,
) -> tuple[GameState, dict[int, list[MoveResult]]]:
    """Use live cargo links to continue each trip after saving or a blocked route."""
    capture = game.scenario.flag_capture_rules
    if capture is None or game.game_over:
        return game, {}
    prizes = [unit for unit in game.units if unit.owner == owner and is_treasure(game, unit)]
    if not prizes:
        return game, {}
    ports, goals = _ports_and_goals(game, owner, deliver_to_location=capture.deliver_to_location)
    if not goals:
        return game, {}
    safe_sea = safe_sea_travel(game, owner)
    reports: dict[int, list[MoveResult]] = {}
    for scheduled in sorted(prizes, key=lambda unit: unit.transported_by is None):
        prize = next((unit for unit in game.units if unit.id == scheduled.id), None)
        if game.game_over or prize is None or prize.hit_points <= 0:
            continue
        if prize.transported_by is None:
            if not capture.capture_any_flag:
                continue
            source = game.world.tile_at(prize.x, prize.y)
            assert source is not None
            available = [unit for unit in game.units if unit.owner == owner and unit.id not in reports
                         and unit.transported_by is None and unit.escorting is None and can_escort_treasure(game, unit)
                         and not game.scenario.rules.units[unit.prototype].abilities & UnitAbility.KING
                         and not any(unit.id == other.transported_by and is_treasure(game, other) for other in game.units)]
            def pickup_distance(unit: Unit) -> int:
                tile = game.world.tile_at(unit.x, unit.y)
                assert tile is not None
                return distance(game.world, tile, source)

            available = sorted(available, key=lambda unit: pickup_distance(unit))
            for pickup_unit in available:
                pickup = _land_route(game, pickup_unit, (source,))
                if pickup is not None:
                    game, pickup_unit = clear_unit_missions_state(game, pickup_unit)
                    game = store_moved_unit(game, pickup_unit)
                    game, pickup_unit, pickup_moves, arrived = _travel(game, pickup_unit, pickup, [], rng)
                    if arrived:
                        game, seized = seize_treasure_state(game, pickup_unit)
                        if seized is not None:
                            pickup_moves.append(MoveResult(MoveStatus.MOVED, EntryIntent.MOVE_FREELY,
                                                           treasure_seized=seized.name))
                    reports[pickup_unit.id] = pickup_moves
                    break
            latest = next((unit for unit in game.units if unit.id == prize.id), None)
            if latest is None:
                continue
            prize = latest
        escort = next((unit for unit in game.units if unit.id == prize.transported_by), None)
        if escort is None:
            continue
        if escort.id not in reports:
            reports[escort.id] = []
        if escort.transported_by is not None:
            ship = next((unit for unit in game.units if unit.id == escort.transported_by), None)
            if ship is not None and ship.id not in reports and game.scenario.rules.units[ship.prototype].domain == UnitDomain.SEA:
                reports[ship.id] = []
                landing = _best_landing(game, ship, escort, ports, goals, safe_sea)
                if landing is not None:
                    game, reports = _take_landing(game, escort, ship, landing, reports, rng, safe_sea=safe_sea)
            continue
        land_path = _land_route(game, escort, goals)
        if land_path is not None:
            game, cleared_escort = clear_unit_missions_state(game, escort)
            game = store_moved_unit(game, cleared_escort)
            game, land_moves = _take_land_route(game, cleared_escort, land_path, reports[escort.id], rng)
            reports[escort.id] = land_moves
            continue
        trip = _rendezvous(game, escort, ports, goals, safe_sea,
                           [unit for unit in game.units if unit.owner == owner and unit.id not in reports])
        if trip is None:
            continue
        ship, shore_path, pickup_path, landing = trip
        game, port_escort, land_moves, at_port = _travel(game, escort, shore_path, reports[escort.id], rng)
        reports[escort.id] = land_moves
        game, ship, sea_moves, ship_ready = _travel(game, ship, pickup_path, [], rng)
        reports[ship.id] = sea_moves
        if at_port and ship_ready and port_escort.movement_remaining > EPSILON:
            game = board_transport_state(game, port_escort, ship)
            game, reports = _take_landing(game, port_escort, ship, landing, reports, rng, safe_sea=safe_sea)
    return game, reports
