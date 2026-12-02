"""Turn-guarded human selection and basic unit orders."""
from collections.abc import Callable
from dataclasses import dataclass, field

from .air_missions import AirBase, rebase_aircraft
from .bombardment import BombardResult, BombardTarget, bombard_target, can_bombard, damage_improvement, fire_bombardment
from .cities import City
from .city_growth import can_join_city, join_city
from .city_founding import can_found_city, found_city_state
from .city_names import next_city_name
from .diplomacy_actions import declare_war
from civ3_ai.explorer_ai import ExplorationPlan, advance_exploration_plan, plan_exploration
from .hydrology import is_water, land_strip
from .pathfinding import EPSILON, find_goto_path, find_path
from .treasure import deliver_treasure, is_treasure, seizable_treasure, seize_treasure
from .turn_controller import TurnController
from .unit_entry import EntryIntent, entry_opponent, resolve_entry, transported_units, transports_to_board
from .unit_lifecycle import RemovalResult, disband_reward, disband_unit, regicide_survival_after_removal
from .unit_missions import clear_unit_missions
from .unit_movement import MoveResult, MoveStatus, PathProgress, board_transport, follow_path, move_unit
from .unit_rules import UnitAbility, UnitDomain, UnitOrder
from .unit_turns import fortify_unit, max_hit_points, skip_unit_turn, wake_unit
from .unit_upgrade import UpgradeQuote, upgrade_quote
from .units import Unit
from .victory import check_victory_point_limit
from .visibility import update_visibility
from civ3_ai.worker_ai import WorkerPlan, advance_worker_plan, plan_worker
from .worker_jobs import JobCompletion, assign_worker_job_state, cancel_worker_job, turns_to_finish
from .worker_rules import can_work, replaced_improvements
from .world import Overlay, Tile


def _ignore_move(movement: MoveResult) -> None:
    return


class UnitAlreadyMoved(ValueError):
    """A spent unit was clicked and cannot become the active unit."""


@dataclass(frozen=True)
class WarMoveRequest:
    unit: int
    turn: int
    source: tuple[int, int]
    destination: tuple[int, int]
    opponent: int


@dataclass(frozen=True)
class WarBombardRequest:
    unit: int
    turn: int
    source: tuple[int, int]
    target: BombardTarget

    @property
    def opponent(self) -> int:
        return self.target.opponent


@dataclass(frozen=True)
class DisbandRequest:
    unit: int
    turn: int
    point: tuple[int, int]
    shields: int
    cargo: tuple[int, ...]
    eliminates: bool


@dataclass(frozen=True)
class FoundingRequest:
    unit: int
    turn: int
    point: tuple[int, int]
    suggested_name: str


@dataclass(frozen=True)
class StopWorkRequest:
    unit: int
    turn: int
    point: tuple[int, int]
    job: int
    progress: float
    turns: int | None


@dataclass(frozen=True)
class WorkerChoice:
    job: int
    name: str
    turns: int | None


@dataclass(frozen=True)
class WorkerRequest:
    unit: int
    turn: int
    point: tuple[int, int]
    job: int
    replaced: Overlay


@dataclass
class HumanUnits:
    controller: TurnController
    selected: int | None = None
    _routes_resumed_turn: int = -1
    _selection_turn: int = -1
    _started_turn: int = -1
    _waiting: list[int] = field(default_factory=list)

    @property
    def active(self) -> bool:
        game = self.controller.game
        turn = self.controller.human_turn
        return (not game.observer_mode and turn is not None and turn.turn == game.turn and not turn.defeated
                and not game.players[turn.owner].has_played_current_turn)

    def current(self) -> Unit | None:
        game = self.controller.game
        return next((unit for unit in game.units if unit.id == self.selected
                     and unit.owner == game.human_player and unit.hit_points > 0), None)

    def begin_turn(self) -> Unit | None:
        """Select once per human turn, after persistent orders have run."""
        if not self.active:
            self.clear_selection()
            return None
        turn = self.controller.game.turn
        if self._started_turn == turn:
            return self.current()
        self.clear_selection()
        self._started_turn = turn
        return self.next_unit()

    def clear_selection(self) -> None:
        self.selected = None
        self._waiting.clear()

    def select_tile(self, x: int, y: int, *, activate: bool = False) -> Unit | None:
        return self.select_tile_state(x, y, activate=activate)[1]

    def select_tile_state(self, x: int, y: int, *, activate: bool = False) -> tuple["HumanUnits", Unit | None]:
        if not self.active:
            raise ValueError('Unit selection requires your active turn')
        game = self.controller.game
        candidates = tuple(unit for unit in self.owned_stack(x, y) if not is_treasure(game, unit))
        if activate:
            candidates = tuple(unit for unit in candidates if self._can_activate_map_unit(unit)) or candidates
        ids = [unit.id for unit in candidates]
        index = (ids.index(self.selected) + 1) % len(ids) if self.selected in ids else 0
        unit = candidates[index] if candidates else None
        if activate:
            if unit is not None:
                self._activate_map_unit(unit)
        else:
            self.selected = unit.id if unit else None
        return self, unit

    def owned_stack(self, x: int, y: int) -> tuple[Unit, ...]:
        game = self.controller.game
        tile = game.world.tile_at(x, y)
        return tuple(unit for unit in game.units if tile is not None
                     and (unit.x, unit.y) == (tile.x, tile.y)
                     and unit.owner == game.human_player and unit.hit_points > 0)

    def activate_stack_unit(self, x: int, y: int, unit_id: int) -> Unit:
        unit = next((unit for unit in self.owned_stack(x, y) if unit.id == unit_id), None)
        if not self.active or unit is None:
            raise ValueError('This unit is no longer available on the selected tile')
        self._activate_map_unit(unit)
        return unit

    def _activate_map_unit(self, unit: Unit) -> None:
        if not self._can_activate_map_unit(unit):
            self._clear_missions(unit)
            raise UnitAlreadyMoved('This unit has already moved.')
        if unit.worker_job is None:
            self._cancel(unit)
        self.selected = unit.id

    def _can_activate_map_unit(self, unit: Unit) -> bool:
        # A spent unit may still need a stop-work confirmation or cargo orders.
        return not is_treasure(self.controller.game, unit) and (
                unit.movement_remaining > EPSILON or unit.worker_job is not None
                or unit.transported_by is not None
                or any(passenger.transported_by == unit.id for passenger in self.controller.game.units))

    def stack_fortification_targets(self, x: int, y: int, *, fortify: bool) -> tuple[Unit, ...]:
        prototypes = self.controller.game.scenario.rules.units
        return tuple(unit for unit in self.owned_stack(x, y) if unit.fortified != fortify
                     and (not fortify or prototypes[unit.prototype].orders & UnitOrder.FORTIFY))

    def set_stack_fortification(self, x: int, y: int, *, fortify: bool) -> int:
        if not self.active:
            raise ValueError('Stack orders require your active turn')
        targets = self.stack_fortification_targets(x, y, fortify=fortify)
        if fortify:
            for unit in targets:
                fortify_unit(unit, game=self.controller.game)
            if any(unit.id == self.selected for unit in targets):
                self.after_order()
        else:
            for unit in targets:
                wake_unit(unit)
            awakened = {unit.id for unit in targets}
            ready = next((unit for unit in self.available_units() if unit.id in awakened), None)
            if ready is not None:
                self.selected = ready.id
        return len(targets)

    def transport_roster(self) -> tuple[Unit, ...]:
        selected = self.current()
        if not self.active or selected is None:
            return ()
        game = self.controller.game
        carrier = selected
        if selected.transported_by is not None:
            found = next((unit for unit in game.units if unit.id == selected.transported_by
                          and unit.owner == selected.owner), None)
            if found is None:
                return ()
            carrier = found
        if game.scenario.rules.units[carrier.prototype].capacity <= 0:
            return ()
        return (carrier, *(unit for unit in game.units if unit.transported_by == carrier.id
                           and unit.owner == carrier.owner and unit.hit_points > 0))

    def select_transport_unit(self, unit_id: int) -> None:
        unit = next((unit for unit in self.transport_roster() if unit.id == unit_id), None)
        if unit is None:
            raise ValueError('This unit is no longer on the selected transport')
        self._activate_map_unit(unit)

    def transport_order(self) -> str:
        if self._unloading_passengers():
            return 'Unload'
        return 'Load' if self.boarding_options() else ''

    def treasure_target(self, escort: Unit | None = None) -> Unit | None:
        escort = self.current() if escort is None else escort
        game = self.controller.game
        if not self.active or escort is None or escort.owner != game.human_player:
            return None
        return seizable_treasure(game, escort)

    def seize_treasure(self, escort: Unit | None = None) -> str:
        escort = self._require() if escort is None else escort
        game = self.controller.game
        if not self.active or escort.owner != game.human_player or escort not in game.units:
            raise ValueError('Select one of your units during your turn')
        prize = seize_treasure(game, escort)
        if prize is None:
            raise ValueError('This unit has no treasure to seize')
        self._cancel(escort)
        self.selected = escort.id
        delivered = deliver_treasure(game, escort, (prize,))
        if delivered is not None and delivered.points:
            check_victory_point_limit(game)
        return delivered.notice() if delivered is not None else f'{escort.name} seized {prize.name}'

    def _unloading_passengers(self) -> tuple[Unit, ...]:
        roster = self.transport_roster()
        unit = self.current()
        if unit is None or len(roster) < 2:
            return ()
        game = self.controller.game
        passengers = roster[1:] if unit.id == roster[0].id else (unit,)
        if any(city.owner == unit.owner and (city.x, city.y) == (unit.x, unit.y) for city in game.cities):
            return passengers
        tile = game.world.tile_at(unit.x, unit.y)
        return tuple(passenger for passenger in passengers
                     if resolve_entry(game, passenger, tile, respect_fog=False) is EntryIntent.UNLOAD)

    def boarding_options(self) -> tuple[Unit, ...]:
        unit = self.current()
        if not self.active or unit is None or unit.transported_by is not None or unit.movement_remaining <= EPSILON:
            return ()
        game = self.controller.game
        tile = game.world.tile_at(unit.x, unit.y)
        return tuple(transports_to_board(game, unit, tile)) if tile is not None else ()

    def apply_transport_order(self, carrier_id: int | None = None) -> str:
        unit = self._require()
        game = self.controller.game
        passengers = self._unloading_passengers()
        if passengers:
            for passenger in passengers:
                self._cancel(passenger)
                passenger.transported_by = None
            game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules, game.ownership,
                                                game.visibility, only_owner=unit.owner)
            return f'Unloaded {len(passengers)} unit(s)'
        options = self.boarding_options()
        if options:
            carrier = options[0] if carrier_id is None else next(
                (candidate for candidate in options if candidate.id == carrier_id), None)
            if carrier is None:
                raise ValueError('This transport is no longer available')
            board_transport(game, unit, carrier)
            self.controller.ai.plans.pop(unit.id, None)
            return f'{unit.name} boarded {carrier.name}'
        raise ValueError('No transport order is available here')

    def available_units(self) -> tuple[Unit, ...]:
        """Units needing orders; inspecting them never cancels an existing job."""
        if not self.active:
            return ()
        game = self.controller.game
        return tuple(unit for unit in game.units
                     if unit.owner == game.human_player and unit.hit_points > 0
                     and not is_treasure(game, unit)
                     and unit.transported_by is None and unit.movement_remaining > EPSILON and not unit.fortified
                     and unit.worker_job is None and unit.goto_destination is None and not (unit.exploring or unit.automating))

    def _selection_queue(self) -> tuple[Unit, ...]:
        if not self.active:
            raise ValueError('Unit selection requires your active turn')
        turn = self.controller.game.turn
        if self._selection_turn != turn:
            self._waiting.clear()
            self._selection_turn = turn
        available = self.available_units()
        live = {unit.id for unit in available}
        self._waiting[:] = [identifier for identifier in self._waiting if identifier in live]
        return available

    def next_unit(self) -> Unit | None:
        return self.next_unit_state()[1]

    def next_unit_state(self, wait: bool = False) -> tuple["HumanUnits", Unit | None]:
        if not self.active:
            raise ValueError('Unit selection requires your active turn')
        turn = self.controller.game.turn
        if self._selection_turn != turn:
            self._waiting.clear()
            self._selection_turn = turn
        available = self.available_units()
        live = {unit.id for unit in available}
        self._waiting[:] = [identifier for identifier in self._waiting if identifier in live]
        if wait:
            required = self._require()
            if required not in available:
                raise ValueError('This unit is not waiting for orders')
            if required.id not in self._waiting:
                self._waiting.append(required.id)
        candidates = [unit for unit in available if unit.id not in self._waiting]
        unit: Unit | None = None
        if candidates:
            ids = [unit.id for unit in candidates]
            index = (ids.index(self.selected) + 1) % len(ids) if self.selected in ids else 0
            unit = candidates[index]
        elif self._waiting:
            identifier = self._waiting.pop(0)
            unit = next(unit for unit in available if unit.id == identifier)
        self.selected = unit.id if unit is not None else None
        return self, unit

    def after_order(self) -> Unit | None:
        """Advance only after a command; manual inspection remains stable."""
        return self.after_order_state()[1]

    def after_order_state(self) -> tuple["HumanUnits", Unit | None]:
        if not self.active:
            self.selected = None
            return self, None
        unit = self.current()
        if unit is not None and unit in self.available_units():
            return self, unit
        return self.next_unit_state()

    def wait(self) -> Unit | None:
        return self.next_unit_state(True)[1]

    def _require(self) -> Unit:
        unit = self.current()
        if not self.active or unit is None:
            raise ValueError('Select one of your units during your turn')
        return unit

    def _cancel(self, unit: Unit) -> None:
        self._clear_missions(unit)
        cancel_worker_job(unit)
        wake_unit(unit)

    def _clear_missions(self, unit: Unit) -> None:
        clear_unit_missions(self.controller.game, unit)
        self.controller.ai.plans.pop(unit.id, None)

    def move_to_state(self, x: int, y: int) -> tuple[TurnController, PathProgress]:
        unit = self._require()
        if unit.movement_remaining <= EPSILON:
            raise ValueError('This unit has no movement remaining')
        game = self.controller.game
        tile = game.world.tile_at(x, y)
        if tile is None:
            raise ValueError('Destination is outside the map')
        path = find_goto_path(game, unit, tile)
        if not path.reachable:
            raise ValueError('No available route to this tile')
        self._cancel(unit)
        unit.goto_destination = (tile.x, tile.y)
        result = follow_path(game, unit, path, rng=self.controller.rng)
        self._retain_route(unit, result)
        return self.controller, result

    def move_to(self, x: int, y: int) -> PathProgress:
        _, result = self.move_to_state(x, y)
        return result

    def can_go_to(self) -> bool:
        unit = self.current()
        if not self.active or unit is None or unit.movement_remaining <= EPSILON:
            return False
        kind = self.controller.game.scenario.rules.units[unit.prototype]
        return (kind.domain != UnitDomain.AIR and not kind.abilities & UnitAbility.IMMOBILE
                and bool(kind.orders & UnitOrder.GO_TO))

    def move_step_state(self, x: int, y: int) -> tuple[TurnController, MoveResult]:
        unit = self._require()
        game = self.controller.game
        tile = game.world.tile_at(x, y)
        result = move_unit(game, unit, tile, rng=self.controller.rng)
        if result.status in (MoveStatus.MOVED, MoveStatus.COMBAT):
            self._cancel(unit)
            if unit.transported_by is not None:
                fortify_unit(unit)
        return self.controller, result

    def move_step(self, x: int, y: int) -> MoveResult:
        _, result = self.move_step_state(x, y)
        return result

    def request_war_move(self, x: int, y: int) -> WarMoveRequest | None:
        unit = self._require()
        game = self.controller.game
        source = game.world.tile_at(unit.x, unit.y)
        destination = game.world.tile_at(x, y)
        if (unit.movement_remaining <= EPSILON or source is None
                or destination not in game.world.neighbors(source)
                or resolve_entry(game, unit, destination) is not EntryIntent.WAR_DECLARATION):
            return None
        assert destination is not None
        if (game.scenario.rules.units[unit.prototype].domain == UnitDomain.SEA
                and land_strip(game.world, source, destination)):
            return None
        point = destination.x, destination.y
        opponent = entry_opponent(game, unit, destination)
        if opponent is None:
            return None
        return WarMoveRequest(unit.id, game.turn, (unit.x, unit.y), point, opponent)

    def confirm_war_move(self, request: WarMoveRequest) -> MoveResult:
        if self.request_war_move(*request.destination) != request:
            raise ValueError('This movement order has changed')
        game = self.controller.game
        declare_war(game, game.human_player, request.opponent, rng=self.controller.rng)
        return self.move_step(*request.destination)

    def request_war_bombardment(self, x: int, y: int) -> WarBombardRequest | None:
        unit = self._require()
        game = self.controller.game
        tile = game.world.tile_at(x, y)
        if tile is None or not can_bombard(game, unit):
            return None
        target = bombard_target(game, unit, tile)
        if target is None or target.opponent == unit.owner or game.diplomacy.at_war(unit.owner, target.opponent):
            return None
        return WarBombardRequest(unit.id, game.turn, (unit.x, unit.y), target)

    def confirm_war_bombardment(self, request: WarBombardRequest) -> BombardResult:
        if self.request_war_bombardment(*request.target.point) != request:
            raise ValueError('This bombardment order has changed')
        game = self.controller.game
        declare_war(game, game.human_player, request.opponent, rng=self.controller.rng)
        return self.bombard(*request.target.point)

    def bombard(self, x: int, y: int) -> BombardResult:
        unit = self._require()
        game = self.controller.game
        tile = game.world.tile_at(x, y)
        if tile is None:
            raise ValueError('Target is outside the map')
        return fire_bombardment(game, unit, tile, self.controller.rng)

    def rebase(self, x: int, y: int) -> AirBase:
        unit = self._require()
        game = self.controller.game
        tile = game.world.tile_at(x, y)
        if tile is None:
            raise ValueError('Destination is outside the map')
        return rebase_aircraft(game, unit, tile)

    def available_upgrade(self) -> UpgradeQuote | None:
        unit = self.current()
        return upgrade_quote(self.controller.game, unit) if self.active and unit is not None else None

    def pillage_target(self) -> tuple[Tile, Overlay] | None:
        unit = self.current()
        if not self.active or unit is None or unit.transported_by is not None or unit.movement_remaining <= EPSILON:
            return None
        game = self.controller.game
        kind = game.scenario.rules.units[unit.prototype]
        if kind.domain != UnitDomain.LAND or not kind.orders & UnitOrder.PILLAGE:
            return None
        point = (unit.x, unit.y)
        tile = game.world.tile_at(*point)
        if tile is None or any((city.x, city.y) == point for city in game.cities):
            return None
        claim = game.ownership.get(point)
        owner = next((city.owner for city in game.cities if city.id == claim), None)
        if owner is not None and owner != unit.owner and not game.diplomacy.at_war(unit.owner, owner):
            return None
        for flag in (Overlay.AIRFIELD, Overlay.RADAR_TOWER, Overlay.OUTPOST, Overlay.BARRICADE,
                     Overlay.FORTRESS, Overlay.MINE, Overlay.IRRIGATION, Overlay.RAILROAD, Overlay.ROAD):
            if tile.overlays & flag:
                if (flag in (Overlay.AIRFIELD, Overlay.RADAR_TOWER, Overlay.OUTPOST)
                        and tile.installation_owner not in (None, unit.owner)
                        and not game.diplomacy.at_war(unit.owner, tile.installation_owner)):
                    continue
                return tile, flag
        return None

    def joinable_city(self) -> City | None:
        unit = self.current()
        if not self.active or unit is None or unit.transported_by is not None or unit.movement_remaining <= EPSILON:
            return None
        game = self.controller.game
        city = next((city for city in game.cities if city.owner == unit.owner
                     and (city.x, city.y) == (unit.x, unit.y)), None)
        return city if city is not None and can_join_city(game, unit, city) else None

    def join_city(self) -> City:
        unit = self._require()
        game = self.controller.game
        city = self.joinable_city()
        if city is None:
            raise ValueError('This unit cannot join a city here')
        join_city(game, unit, city)
        return city

    def pillage(self) -> str:
        unit = self._require()
        target = self.pillage_target()
        if target is None:
            raise ValueError('No improvement can be pillaged here')
        self._cancel(unit)
        unit.movement_remaining = 0
        tile, improvement = target
        damage_improvement(self.controller.game, tile, improvement)
        return f'Pillaged {(improvement.name or "improvement").lower().replace("_", " ")}'

    def upgrade(self) -> str:
        unit = self._require()
        game = self.controller.game
        player = game.players[unit.owner]
        quote = upgrade_quote(game, unit)
        if quote is None:
            raise ValueError('No upgrade is available here')
        if player.gold < quote.gold:
            raise ValueError('The treasury cannot afford this upgrade')
        source = game.scenario.rules.units[unit.prototype]
        target = game.scenario.rules.units[quote.prototype]
        damage = max_hit_points(game, unit) - unit.hit_points
        self._cancel(unit)
        unit.prototype = quote.prototype
        if unit.name == source.name:
            unit.name = target.name
        unit.hit_points = max(1, max_hit_points(game, unit) - damage)
        unit.movement_remaining = 0
        unit.defensive_bombards_remaining = 0
        player.gold -= quote.gold
        update_visibility(game.world, game.cities, game.units, game.scenario.rules, game.ownership,
                          game.visibility, only_owner=unit.owner)
        return f'{source.name} upgraded to {target.name} for {quote.gold} gold'

    def skip_state(self) -> TurnController:
        unit = self._require()
        self._cancel(unit)
        game = self.controller.game
        skip_unit_turn(game, unit)
        unit_index = next(index for index, candidate in enumerate(game.units) if candidate.id == unit.id)
        game.units[unit_index] = unit
        self.controller.game = game
        return self.controller

    def skip(self) -> None:
        self.skip_state()

    def fortify_state(self) -> TurnController:
        unit = self._require()
        if not self.controller.game.scenario.rules.units[unit.prototype].orders & UnitOrder.FORTIFY:
            raise ValueError('This unit cannot fortify')
        game = self.controller.game
        fortify_unit(unit, game=game)
        unit_index = next(index for index, candidate in enumerate(game.units) if candidate.id == unit.id)
        game.units[unit_index] = unit
        self.controller.game = game
        return self.controller

    def fortify(self) -> None:
        self.fortify_state()

    def wake(self) -> None:
        self._cancel(self._require())

    def request_stop_work(self) -> StopWorkRequest:
        unit = self._require()
        if unit.worker_job is None:
            raise ValueError('This unit has no active worker job')
        game = self.controller.game
        return StopWorkRequest(unit.id, game.turn, (unit.x, unit.y), unit.worker_job,
                               unit.worker_progress, turns_to_finish(game, unit, unit.worker_job))

    def confirm_stop_work(self, request: StopWorkRequest) -> None:
        if self.request_stop_work() != request:
            raise ValueError('The worker or job changed; choose Stop Work again')
        # Stopping work does not refund movement already spent this turn.
        unit = self._require()
        self._clear_missions(unit)
        cancel_worker_job(unit)

    def worker_choices(self) -> tuple[WorkerChoice, ...]:
        unit = self.current()
        if (not self.active or unit is None or unit.transported_by is not None
                or unit.worker_job is not None or unit.movement_remaining <= EPSILON):
            return ()
        game = self.controller.game
        return tuple(WorkerChoice(index, job.name, turns_to_finish(game, unit, index))
                     for index, job in enumerate(game.scenario.rules.worker_jobs)
                     if can_work(game, unit, index))

    def request_work(self, job: int) -> WorkerRequest:
        unit = self._require()
        if unit.worker_job is not None:
            raise ValueError('Stop the current worker job before starting another')
        game = self.controller.game
        tile = game.world.tile_at(unit.x, unit.y)
        if tile is None or unit.movement_remaining <= EPSILON or not can_work(game, unit, job, tile):
            raise ValueError('This worker job is unavailable here')
        return WorkerRequest(unit.id, game.turn, (tile.x, tile.y), job,
                             replaced_improvements(tile, game.scenario.rules.worker_jobs[job]))

    def confirm_work(self, request: WorkerRequest) -> JobCompletion | None:
        if self.request_work(request.job) != request:
            raise ValueError('The worker or tile changed; choose this job again')
        return self._start_worker_job(request.job)[1]

    def _start_worker_job(self, job: int) -> tuple[TurnController, JobCompletion | None]:
        unit = self._require()
        game = self.controller.game
        self._clear_missions(unit)
        updated_game, _, completion = assign_worker_job_state(game, unit, job)
        self.controller.game = updated_game
        return self.controller, completion

    def work_state(self, job: int) -> tuple[TurnController, JobCompletion | None]:
        self.request_work(job)
        return self._start_worker_job(job)

    def work(self, job: int) -> JobCompletion | None:
        _, completion = self.work_state(job)
        return completion

    def can_found(self) -> bool:
        unit = self.current()
        return (self.active and unit is not None and unit.transported_by is None
                and unit.movement_remaining > EPSILON and can_found_city(self.controller.game, unit))

    def request_founding(self) -> FoundingRequest:
        unit = self._require()
        if not self.can_found():
            raise ValueError('This unit cannot found a city here')
        game = self.controller.game
        return FoundingRequest(unit.id, game.turn, (unit.x, unit.y), next_city_name(game, unit.owner))

    def confirm_founding(self, request: FoundingRequest, name: str) -> City:
        unit = self._require()
        if (request.unit != unit.id or request.turn != self.controller.game.turn
                or request.point != (unit.x, unit.y) or not self.can_found()):
            raise ValueError('The settler or turn has changed; choose Found City again')
        updated_game, city = found_city_state(self.controller.game, unit, name.strip(), rng=self.controller.rng)
        self.controller.game = updated_game
        self.selected = None
        return city

    def _retain_route(self, unit: Unit, result: PathProgress) -> None:
        if (result.cancelled or result.stopped is None
                or result.stopped.status != MoveStatus.EXHAUSTED):
            unit.goto_destination = None

    def toggle_exploration(self, *, report_move: Callable[[MoveResult], None] = _ignore_move) -> str:
        unit = self._require()
        game = self.controller.game
        if unit.exploring:
            self._cancel(unit)
            return 'Exploration stopped'
        if (unit.transported_by is not None or unit.movement_remaining <= EPSILON
                or not game.scenario.rules.units[unit.prototype].orders & UnitOrder.EXPLORE):
            raise ValueError('This unit cannot explore now')
        self._cancel(unit)
        unit.action = 'explore'
        self.continue_exploration(unit, report_move=report_move)
        return 'Exploring' if unit.exploring else 'Exploration stopped'

    def continue_exploration(self, unit: Unit, *, report_move: Callable[[MoveResult], None] = _ignore_move) -> None:
        game = self.controller.game
        if unit.movement_remaining <= EPSILON:
            return
        plans = self.controller.ai.plans
        stored = plans.get(unit.id)
        plan = None
        if isinstance(stored, ExplorationPlan):
            target = stored.path.destination
            knowledge = game.visibility[unit.owner]
            tile = game.world.tile_at(*target)
            if tile is not None and target not in knowledge.known:
                path = find_path(game, unit, tile)
                if path.steps:
                    plan = ExplorationPlan(path, stored.score)
                    knowledge.exploration_targets[unit.id] = target
        if plan is None:
            plan = plan_exploration(game, unit)
        while plan is not None and unit.movement_remaining > EPSILON:
            previous_target = plan.path.destination
            step = advance_exploration_plan(game, unit, plan, rng=None)
            if step.game is not None:
                self.controller.game = game = step.game
            movement = step.movement
            if movement is not None:
                report_move(movement)
            if not unit.exploring or (movement is not None and (
                    movement.status not in (MoveStatus.MOVED, MoveStatus.EXHAUSTED)
                    or movement.combat is not None or movement.raid is not None
                    or movement.camp_cleared)):
                self._clear_missions(unit)
                return
            plan = step.plan
            if plan is not None:
                plans[unit.id] = plan
                if movement is not None and movement.status is MoveStatus.EXHAUSTED:
                    return
                continue
            plans.pop(unit.id, None)
            if unit.movement_remaining <= EPSILON:
                return
            plan = plan_exploration(game, unit)
            if plan is not None and plan.path.destination == previous_target:
                plan = None
        if plan is None:
            self._clear_missions(unit)

    def toggle_worker_automation(self, *, report_move: Callable[[MoveResult], None] = _ignore_move,
                                 report_job: Callable[[JobCompletion], None] | None = None) -> str:
        unit = self._require()
        game = self.controller.game
        if unit.automating:
            self._clear_missions(unit)
            return 'Worker automation stopped'
        prototype = game.scenario.rules.units[unit.prototype]
        if (unit.transported_by is not None or not prototype.orders & UnitOrder.AUTOMATE
                or (unit.worker_job is None and unit.movement_remaining <= EPSILON)):
            raise ValueError('This unit cannot start automation now')
        self._clear_missions(unit)
        wake_unit(unit)
        unit.action = 'automate'
        self.continue_automated_work(unit, report_move=report_move, report_job=report_job)
        return 'Worker automated' if unit.automating else 'No reachable improvements'

    def continue_automated_work(self, unit: Unit, *, report_move: Callable[[MoveResult], None] = _ignore_move,
                                report_job: Callable[[JobCompletion], None] | None = None) -> None:
        game = self.controller.game
        if unit.worker_job is not None or unit.movement_remaining <= EPSILON:
            return
        stored = self.controller.ai.plans.get(unit.id)
        plan = None
        if isinstance(stored, WorkerPlan):
            tile = game.world.tile_at(*stored.path.destination)
            claim = game.ownership.get(stored.path.destination)
            owned = any(city.id == claim and city.owner == unit.owner for city in game.cities)
            if tile is not None and owned and can_work(game, unit, stored.job, tile):
                path = find_path(game, unit, tile)
                if path.reachable:
                    plan = WorkerPlan(path, stored.job)
        if plan is None:
            plan = plan_worker(game, unit)
        if plan is None:
            self._clear_missions(unit)
            return
        while unit.movement_remaining > EPSILON:
            step = advance_worker_plan(game, unit, plan, rng=None)
            if step.game is not None:
                self.controller.game = game = step.game
            if step.movement is not None:
                report_move(step.movement)
            if step.completion is not None and report_job is not None:
                report_job(step.completion)
            if step.plan is None or not unit.automating or unit.transported_by is not None or (
                    step.movement is not None and step.movement.camp_cleared):
                self._clear_missions(unit)
                return
            plan = step.plan
            self.controller.ai.plans[unit.id] = plan
            if step.movement is None or step.movement.status is MoveStatus.EXHAUSTED:
                return

    def continue_routes(
        self, *, report_automated_move: Callable[[MoveResult], None] = _ignore_move,
        report_automated_job: Callable[[JobCompletion], None] | None = None,
    ) -> tuple[tuple[int, PathProgress], ...]:
        if not self.active:
            raise ValueError('Movement continuation requires your active turn')
        game = self.controller.game
        if self._routes_resumed_turn == game.turn:
            return ()
        self._routes_resumed_turn = game.turn
        results: list[tuple[int, PathProgress]] = []
        for unit in tuple(game.units):
            if (unit.owner != game.human_player
                    or unit.fortified or unit.movement_remaining <= EPSILON
                    or (unit.goto_destination is None and not (unit.exploring or unit.automating))
                    or not any(other.id == unit.id for other in game.units)):
                continue
            if unit.exploring:
                self.continue_exploration(unit, report_move=report_automated_move)
                continue
            if unit.automating:
                self.continue_automated_work(unit, report_move=report_automated_move, report_job=report_automated_job)
                continue
            if unit.goto_destination is None:
                continue
            destination = game.world.tile_at(*unit.goto_destination)
            if destination is None:
                unit.goto_destination = None
                continue
            # Replan against current terrain, ownership and visibility each turn.
            path = find_goto_path(game, unit, destination)
            result = follow_path(game, unit, path, rng=self.controller.rng)
            self._retain_route(unit, result)
            results.append((unit.id, result))
        return tuple(results)

    def request_disband(self) -> DisbandRequest:
        unit = self._require()
        game = self.controller.game
        if not game.scenario.rules.units[unit.prototype].orders & UnitOrder.DISBAND:
            raise ValueError('This unit cannot be disbanded')
        tile = game.world.tile_at(unit.x, unit.y)
        cargo = tuple(sorted(other.id for other in transported_units(game, unit)
                             if not is_treasure(game, other) or tile is None or is_water(tile)))
        removed = {unit.id, *cargo}
        survives = regicide_survival_after_removal(game, unit.owner, removed)
        if survives is None:
            survives = (any(city.owner == unit.owner and city.size > 0 for city in game.cities)
                        or any(other.owner == unit.owner and other.id not in removed
                               and game.scenario.rules.units[other.prototype].orders & UnitOrder.BUILD_CITY
                               for other in game.units))
        return DisbandRequest(unit.id, game.turn, (unit.x, unit.y), disband_reward(game, unit),
                              cargo, not survives)

    def confirm_disband(self, request: DisbandRequest) -> RemovalResult:
        if self.request_disband() != request:
            raise ValueError('The unit or disband outcome changed; choose Disband again')
        unit = self._require()
        result = disband_unit(self.controller.game, unit)
        self.selected = None
        return result
