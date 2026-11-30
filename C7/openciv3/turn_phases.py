"""Ordered movement-end and economic-round phases for the typed engine."""
from dataclasses import dataclass
from random import Random

from .barbarian_spawning import spawn_barbarians
from .city_culture import advance_city_culture_state, refresh_ownership_state
from .city_growth import advance_city_growth_result
from .city_lifecycle import destroy_city
from .city_production import advance_building_production, advance_unit_production_state
from .citizen_moods import recalculate_moods
from .corruption import corruption_levels
from .game_state import GameState
from .hydrology import Hydrology
from .history import record_player_history_state
from .naval_risk import hazardous_waters, safe_sea_travel
from civ3_ai.production_ai import choose_production, worker_production_types
from .research import advance_research_result
from .starting_bonus import spawn_starting_bonus
from .trade_network import TradeNetwork
from .treasury import TreasuryUpdate, settle_treasury
from .unit_lifecycle import remove_units
from .unit_turns import begin_player_unit_turn_state
from .visibility import update_visibility
from .victory import score_victory_locations
from .worker_jobs import JobCompletion, advance_worker_game_state


@dataclass(frozen=True)
class PlayerRound:
    owner: int
    treasury: TreasuryUpdate
    discovery: int | None
    expanded: tuple[int, ...]
    population_changes: tuple[tuple[int, int], ...]
    units_created: tuple[int, ...]
    buildings_created: tuple[tuple[int, int], ...]
    cities_destroyed: tuple[int, ...]
    destroyed_city_names: tuple[str, ...] = ()


@dataclass(frozen=True)
class MovementEnd:
    jobs: tuple[JobCompletion, ...]
    shipwrecks: tuple[str, ...] = ()


def _sink_exposed_ships(game: GameState, owner: int, rng: Random) -> tuple[str, ...]:
    rules = game.scenario.rules
    seafaring = 'Seafaring' in game.scenario.civilizations[owner].traits
    chance = 0.25 if seafaring else 0.5
    safe_sea = safe_sea_travel(game, owner)
    losses = []
    for ship in game.units:
        if ship.owner != owner or ship.transported_by is not None:
            continue
        kind = rules.units[ship.prototype]
        tile = game.world.tile_at(ship.x, ship.y)
        if tile is not None and hazardous_waters(kind, tile, safe_sea=safe_sea) and rng.random() < chance:
            losses.append(ship)
    remove_units(game, losses)
    return tuple(ship.name for ship in losses)


def end_player_movement(game: GameState, owner: int, *, rng: Random) -> MovementEnd:
    game, result = end_player_movement_state(game, owner, rng=rng)
    return result


def end_player_movement_state(game: GameState, owner: int, *, rng: Random) -> tuple[GameState, MovementEnd]:
    """Commit worker contributions, resolve shipwrecks, and end movement once."""
    player = game.players[owner]
    if player.has_played_current_turn:
        raise ValueError('Player movement phase already ended')
    completed: list[JobCompletion] = []
    for index, unit in enumerate(game.units):
        if unit.owner == owner:
            worker_state = advance_worker_game_state(game, unit)
            game = worker_state[0]
            updated_unit = worker_state[1]
            result = worker_state[2]
            game.units[index] = updated_unit
            if result is not None:
                completed.append(result)
    shipwrecks = _sink_exposed_ships(game, owner, rng)
    game.players[owner].has_played_current_turn = True
    return game, MovementEnd(tuple(completed), shipwrecks)


def advance_economic_round(game: GameState, *, rng: Random, year: int | None = None) -> tuple[PlayerRound, ...]:
    game, reports = advance_economic_round_state(game, rng=rng, year=year)
    return reports


def advance_economic_round_state(game: GameState, *, rng: Random, year: int | None = None) -> tuple[GameState, tuple[PlayerRound, ...]]:
    """Run one completed round's economy and reset units for the next movement.

    The turn controller supplies movement; victory remains a pending phase.
    The scenario calendar supplies the year unless explicitly overridden.
    """
    for player in game.players:
        skip_first = game.turn == 0 and (player.barbarian or player.skip_first_turn)
        if player.included and not player.defeated and not skip_first and not player.has_played_current_turn:
            raise ValueError('All active movement phases must end before the economic round')
    next_year = game.scenario.options.calendar.date(game.turn + 1).year if year is None else year
    barbarians = spawn_barbarians(game, rng=rng)
    for barbarian in barbarians:
        if not any(candidate.id == barbarian.id for candidate in game.units):
            game.units.append(barbarian)
            game.next_unit_id = max(game.next_unit_id, barbarian.id + 1)
    if barbarians:
        game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                            game.ownership, game.visibility)
    score_victory_locations(game)
    game.turn += 1
    game.year = next_year
    reports: list[PlayerRound] = []
    workers = worker_production_types(game)
    for player in game.players_in_order():
        if not player.included or player.defeated:
            continue
        cities = [city for city in game.cities if city.owner == player.civilization]
        bonus_units = spawn_starting_bonus(game, player.civilization)
        for bonus in bonus_units:
            if not any(candidate.id == bonus.id for candidate in game.units):
                game.units.append(bonus)
                game.next_unit_id = max(game.next_unit_id, bonus.id + 1)
        created_units = [unit.id for unit in bonus_units]
        if player.barbarian:
            created_units.extend(unit.id for unit in barbarians)
        corruption = corruption_levels(game)
        hydro = Hydrology.from_world(game.world)
        network = TradeNetwork(game, owner=player.civilization)
        for city in cities:
            city.pop_rush_unhappiness_turns = max(0, city.pop_rush_unhappiness_turns - 1)
            recalculate_moods(game, city, corruption[city.id], network.luxury_count(city), hydro, enter_disorder=True)
        treasury = settle_treasury(game, player, rng=rng)
        player, discovery = advance_research_result(game, player, income=treasury.science_income)
        game.players[player.civilization] = player
        expanded: list[int] = []
        population: list[tuple[int, int]] = []
        created_buildings: list[tuple[int, int]] = []
        destroyed: list[int] = []
        destroyed_names: list[str] = []
        for city in cities:
            city, culture_expanded = advance_city_culture_state(game, city)
            if culture_expanded:
                game = refresh_ownership_state(game)
                expanded.append(city.id)
            city, change = advance_city_growth_result(game, city, hydro)
            city_index = next(index for index, candidate in enumerate(game.cities) if candidate.id == city.id)
            game.cities[city_index] = city
            if change:
                population.append((city.id, change))
            if city.size == 0:
                destroy_city(game, city)
                destroyed.append(city.id)
                destroyed_names.append(city.name)
                continue
            corruption = corruption_levels(game)
            finished = False
            if city.producing_unit is not None:
                updated_city, unit = advance_unit_production_state(game, city, corruption[city.id], hydro)
                city = updated_city
                if unit is not None:
                    if not any(candidate.id == unit.id for candidate in game.units):
                        game.units.append(unit)
                        game.next_unit_id = max(game.next_unit_id, unit.id + 1)
                        game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                                            game.ownership, game.visibility, only_owner=player.civilization)
                    created_units.append(unit.id)
                    finished = True
            elif city.producing_building is not None:
                building = advance_building_production(game, city, corruption[city.id], hydro)
                if building is not None:
                    created_buildings.append((city.id, building.building))
                    finished = True
            game.cities[city_index] = city
            if finished or (city.producing_unit is None and city.producing_building is None and city.producing_inflow is None):
                city = choose_production(game, city, corruption[city.id], rng=rng,
                                         worker_types=workers).apply(city)
                game.cities[city_index] = city
        if created_units:
            game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                                game.ownership, game.visibility)
        game = record_player_history_state(game, player.civilization)[0]
        if player.golden_age_turns:
            player.golden_age_turns -= 1
        reports.append(PlayerRound(player.civilization, treasury, discovery, tuple(expanded),
            tuple(population), tuple(created_units), tuple(created_buildings), tuple(destroyed), tuple(destroyed_names)))
    for player in game.players:
        updated_game, _ = begin_player_unit_turn_state(game, player.civilization)
        game = updated_game
        game.players[player.civilization].has_played_current_turn = False
    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                        game.ownership, game.visibility)
    return game, tuple(reports)
