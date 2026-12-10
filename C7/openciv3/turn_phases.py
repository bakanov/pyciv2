"""Ordered movement-end and economic-round phases for the typed engine."""
from dataclasses import dataclass, replace
from random import Random

from .barbarian_spawning import spawn_barbarians
from .building_rules import BuildingEffect
from .city_culture import advance_city_culture_state, refresh_ownership_state
from .city_governor import govern_city_happiness
from .city_growth import advance_city_growth_result
from .city_lifecycle import CityDestruction, destroy_city_state
from .city_production import (
    WonderRaceLoss, advance_building_production_state, advance_building_units_state, advance_unit_production_state,
    turns_until_building_unit,
)
from .citizen_moods import recalculate_moods_state
from .corruption import corruption_levels
from .game_state import GameState
from .golden_age import start_wonder_golden_age_state
from .human_production import select_human_production, uses_human_production
from .hydrology import Hydrology
from .history import record_player_history_state
from .naval_risk import hazardous_waters, safe_sea_travel
from civ3_ai.production_ai import (
    PRODUCTION_REVIEW_INTERVAL, ProductionChoice, choose_production, choose_treasure_transport, worker_production_types,
)
from civ3_ai.war_strategy import WarStrategy, at_civilization_war
from .diplomacy_loans import settle_loans
from .player_economy import loan_payment_due
from .research import acquire_technologies_state, advance_research_result, great_library_advances
from .starting_bonus import spawn_starting_bonus
from .trade_network import TradeNetwork
from .treasury import TreasuryUpdate, settle_treasury_state
from .unit_lifecycle import remove_units
from .unit_turns import begin_player_unit_turn_state, skip_initial_unit_turns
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
    city_destructions: tuple[CityDestruction, ...] = ()
    library_advances: tuple[int, ...] = ()
    golden_age_started: bool = False
    wonder_race_losses: tuple[WonderRaceLoss, ...] = ()
    completed_production: tuple[tuple[int, str, int], ...] = ()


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
    # Completing an installation can remove its builder from the live roster.
    workers = [unit.id for unit in game.units if unit.owner == owner and unit.worker_job is not None]
    for worker in workers:
        unit = next((candidate for candidate in game.units if candidate.id == worker), None)
        if unit is None or unit.worker_job is None:
            continue
        game, _, result = advance_worker_game_state(game, unit)
        if result is not None:
            completed.append(result)
    shipwrecks = _sink_exposed_ships(game, owner, rng)
    game.players[owner].has_played_current_turn = True
    return game, MovementEnd(tuple(completed), shipwrecks)


def advance_economic_round(game: GameState, *, rng: Random, year: int | None = None) -> tuple[PlayerRound, ...]:
    game, reports = advance_economic_round_state(game, rng=rng, year=year)
    return reports


def _prepare_city_moods(game: GameState, owner: int, hydro: Hydrology,
                        corruption: dict[int, float], network: TradeNetwork) -> None:
    player = game.players[owner]
    for index, city in enumerate(game.cities):
        if city.owner != owner:
            continue
        city.pop_rush_unhappiness_turns = max(0, city.pop_rush_unhappiness_turns - 1)
        fraction, luxuries = corruption[city.id], network.luxury_count(city)
        if game.is_human_controlled(player):
            city = govern_city_happiness(game, city, fraction, luxuries, hydro, enter_disorder=True)
        else:
            city, _ = recalculate_moods_state(game, city, fraction, luxuries, hydro, enter_disorder=True)
        game.cities[index] = city


def advance_economic_round_state(game: GameState, *, rng: Random, year: int | None = None,
                                 war_strategies: dict[int, WarStrategy] | None = None,
                                 production_commitments: dict[int, ProductionChoice] | None = None,
                                 recovery_owners: frozenset[int] = frozenset(),
                                 ) -> tuple[GameState, tuple[PlayerRound, ...]]:
    """Run one completed round's economy and reset units for the next movement.

    The turn controller supplies movement; victory remains a pending phase.
    The scenario calendar supplies the year unless explicitly overridden.
    """
    for player in game.players:
        skip_first = game.turn == 0 and player.sits_out_first_turn
        if player.included and not player.defeated and not skip_first and not player.has_played_current_turn:
            raise ValueError('All active movement phases must end before the economic round')
    # Turn-zero saves made before initial movement was suppressed can still have
    # full movement on units that sat out. Clear it before the recovery check.
    skip_initial_unit_turns(game)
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
    wonder_race_losses: list[WonderRaceLoss] = []
    workers = worker_production_types(game)
    # Roads, installations, and razing can change overlays in this phase.
    # Freshwater classification depends on base terrain and stays valid.
    hydro = Hydrology.from_world(game.world)
    if game.harbor_trade is not None:
        from .harbor_trade import HarborMarket, clear_harbor_markets
        markets = HarborMarket(game, during_round=True)
        markets.refresh_leases()
        for participant in game.players_in_order():
            if participant.included and not participant.defeated:
                owner = participant.civilization
                _prepare_city_moods(game, owner, hydro, corruption_levels(game, owner=owner),
                                    TradeNetwork(game, owner=owner))
        clear_harbor_markets(game, markets)
    for player in game.players_in_order():
        if not player.included:
            continue
        if player.defeated:
            game, _ = record_player_history_state(game, player.civilization)
            continue
        bonus_units = spawn_starting_bonus(game, player.civilization)
        for bonus in bonus_units:
            if not any(candidate.id == bonus.id for candidate in game.units):
                game.units.append(bonus)
                game.next_unit_id = max(game.next_unit_id, bonus.id + 1)
        created_units = [unit.id for unit in bonus_units]
        if player.barbarian:
            created_units.extend(unit.id for unit in barbarians)
        # C# calculates this once before finance, research, and city production.
        corruption = corruption_levels(game, owner=player.civilization)
        if game.harbor_trade is None:
            _prepare_city_moods(game, player.civilization, hydro, corruption,
                                TradeNetwork(game, owner=player.civilization))
        recovery = player.civilization in recovery_owners
        human_production = uses_human_production(game, player.civilization)
        game, player, treasury = settle_treasury_state(game, player, rng=rng, hydro=hydro, recovery=recovery)
        game.players[player.civilization] = player
        strategy = war_strategies.get(player.civilization) if war_strategies is not None else None
        military_share = None
        if strategy is not None and at_civilization_war(game, player.civilization):
            payment = loan_payment_due(game, player.civilization)
            military_share = strategy.with_financing(player.gold, treasury.net_gold - payment,
                                                      emergency_cuts=treasury.emergency_cuts).military_share
        discovery = None
        if not player.defeated:
            game, player, discovery = advance_research_result(game, player, income=treasury.science_income, hydro=hydro)
            game.players[player.civilization] = player
        expanded: list[int] = []
        population: list[tuple[int, int]] = []
        created_buildings: list[tuple[int, int]] = []
        completed_production: list[tuple[int, str, int]] = []
        destroyed: list[CityDestruction] = []
        # A treasury disband can eliminate a Regicide player and raze their cities.
        for city_id in [city.id for city in game.cities if city.owner == player.civilization]:
            city_index = next(index for index, candidate in enumerate(game.cities) if candidate.id == city_id)
            city = game.cities[city_index]
            city, culture_expanded = advance_city_culture_state(game, city)
            if culture_expanded:
                game.cities[city_index] = city
                game = refresh_ownership_state(game)
                expanded.append(city_id)
                city = game.cities[city_index]
            city, change = advance_city_growth_result(game, city, hydro, corruption=corruption[city.id])
            game.cities[city_index] = city
            if change:
                population.append((city.id, change))
            if city.size == 0:
                game, loss = destroy_city_state(game, city)
                destroyed.append(loss)
                corruption = corruption_levels(game, owner=player.civilization)
                continue
            if any(turns_until_building_unit(game, city, item) is not None for item in city.buildings):
                game, city, building_units = advance_building_units_state(game, city)
                created_units.extend(building_units)
            commitment = production_commitments.get(city.id) if production_commitments is not None else None
            committed = (commitment is not None and not treasury.emergency_cuts and not game.is_human_controlled(player)
                         and ((commitment.kind == 'unit' and commitment.index == city.producing_unit)
                              or (commitment.kind == 'building' and commitment.index == city.producing_building)
                              or (commitment.kind == 'wealth' and city.producing_inflow is not None)))
            review_due = (not committed and not game.is_human_controlled(player) and not player.barbarian
                          and (game.turn + city.id) % PRODUCTION_REVIEW_INTERVAL == 0
                          and (military_share is None or city.shields_stored > 0)
                          and (city.producing_unit is not None or city.producing_building is not None))
            if not human_production and not committed and military_share is not None and city.shields_stored == 0:
                city = choose_production(game, city, corruption[city.id], rng=rng, worker_types=workers,
                                         hydro=hydro, military_share=military_share, recovery=recovery).apply(city)
                game.cities[city_index] = city
            finished = False
            if city.producing_unit is not None:
                updated_city, unit = advance_unit_production_state(game, city, corruption[city.id], hydro)
                city = updated_city
                if unit is not None:
                    # The next production decision counts the finished unit on the map.
                    city.producing_unit = None
                    if not any(candidate.id == unit.id for candidate in game.units):
                        game.units.append(unit)
                        game.next_unit_id = max(game.next_unit_id, unit.id + 1)
                        game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                                            game.ownership, game.visibility, only_owner=player.civilization)
                    created_units.append(unit.id)
                    if committed:
                        completed_production.append((city.id, 'unit', unit.prototype))
                    finished = True
            elif city.producing_building is not None:
                was_capital = city.capital
                game, city, building, losses = advance_building_production_state(game, city, corruption[city.id], hydro)
                game.cities[city_index] = city
                wonder_race_losses.extend(losses)
                if building is not None:
                    created_buildings.append((city.id, building.building))
                    if committed:
                        completed_production.append((city.id, 'building', building.building))
                    if city.capital and not was_capital:
                        corruption = corruption_levels(game, owner=player.civilization)
                    finished = True
            elif city.producing_inflow is not None:
                # The treasury has settled this round's inflow. Its zero-cost production clears the shield bank.
                city.shields_stored = 0
                if game.is_human_controlled(player):
                    transport = choose_treasure_transport(game, city, corruption[city.id], hydro=hydro)
                    if transport is not None:
                        city = transport.apply(city)
                elif not committed:
                    city = choose_production(game, city, corruption[city.id], rng=rng,
                                             worker_types=workers, hydro=hydro, military_share=military_share,
                                             recovery=recovery).apply(city)
            game.cities[city_index] = city
            if finished or (city.producing_unit is None and city.producing_building is None and city.producing_inflow is None):
                if human_production:
                    city, _ = select_human_production(game, city, hydro)
                else:
                    city = choose_production(game, city, corruption[city.id], rng=rng,
                                             worker_types=workers, hydro=hydro, military_share=military_share,
                                             recovery=recovery).apply(city)
                game.cities[city_index] = city
            elif review_due and city.producing_inflow is None:
                city = choose_production(game, city, corruption[city.id], rng=rng, worker_types=workers,
                                         hydro=hydro, military_share=military_share, reviewing=True,
                                         recovery=recovery).apply(city)
                game.cities[city_index] = city
        if created_units:
            game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                                game.ownership, game.visibility)
        game = record_player_history_state(game, player.civilization)[0]
        player = game.players[player.civilization]
        if player.golden_age_turns:
            player.golden_age_turns -= 1
            game.players[player.civilization] = player
        buildings = game.scenario.rules.buildings
        golden_age_started = False
        if any(buildings[index].effects & BuildingEffect.WONDER for _, index in created_buildings):
            game, golden_age_started = start_wonder_golden_age_state(game, player.civilization)
        reports.append(PlayerRound(player.civilization, treasury, discovery, tuple(expanded),
            tuple(population), tuple(created_units), tuple(created_buildings), tuple(loss.city_id for loss in destroyed),
            tuple(loss.city_name for loss in destroyed), tuple(destroyed), golden_age_started=golden_age_started,
            completed_production=tuple(completed_production)))
    # Resolve from the completed round's knowledge before applying any grants.
    library_advances = great_library_advances(game)
    for index, report in enumerate(reports):
        advances = library_advances.get(report.owner, ())
        if advances:
            player = game.players[report.owner]
            game, player = acquire_technologies_state(game, player, advances)
            game.players[report.owner] = player
        lost_wonders = tuple(loss for loss in wonder_race_losses if loss.owner == report.owner)
        if advances or lost_wonders:
            reports[index] = replace(report, library_advances=advances, wonder_race_losses=lost_wonders)
    for player in game.players:
        updated_game, _ = begin_player_unit_turn_state(game, player.civilization)
        game = updated_game
        game.players[player.civilization].has_played_current_turn = False
    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                        game.ownership, game.visibility)
    if game.diplomacy.loans:
        game = settle_loans(game)
    return game, tuple(reports)
