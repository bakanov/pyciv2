"""Turn-guarded human selection and basic unit orders."""
from collections.abc import Callable
from dataclasses import dataclass, field

from .air_missions import AirBase, rebase_aircraft_state
from .bombardment import BombardResult, BombardTarget, bombard_target, can_bombard, damage_improvement_state, fire_bombardment_state
from .cities import City
from .city_growth import can_join_city, join_city_state
from .city_founding import can_found_city, found_city_state
from .city_names import next_city_name
from .diplomacy_actions import declare_war_state
from .game_state import GameState
from civ3_ai.explorer_ai import ExplorationPlan, advance_exploration_plan, plan_exploration_state
from .hydrology import is_water, land_strip
from .pathfinding import EPSILON, find_goto_path, find_path
from .treasure import deliver_treasure_state, is_treasure, seizable_treasure, seize_treasure_state
from .turn_controller import TurnController
from .unit_entry import EntryIntent, entry_opponent, movement_denial_message, resolve_entry, transported_units, transports_to_board
from .unit_lifecycle import RemovalResult, disband_reward, disband_unit_state, regicide_survival_after_removal
from .unit_missions import clear_unit_missions, clear_unit_missions_state
from .unit_movement import (MoveResult, MoveStatus, PathProgress, board_transport_state, follow_path_state,
                            move_unit_state, store_moved_unit)
from .unit_rules import UnitAbility, UnitDomain, UnitOrder
from .unit_turns import (fortify_on_map_state, fortify_unit_state, max_hit_points, skip_unit_turn,
                         wake_unit, wake_unit_state)
from .unit_upgrade import UpgradeQuote, upgrade_quote
from .units import Unit
from .victory import check_victory_point_limit_state
from .visibility import update_visibility
from .worker_automation import AutomatedWorkPlan, can_automate_worker, keep_automated_job, plan_automated_work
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
    is_village: bool = False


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


@dataclass(frozen=True)
class ContinuedOrder:
    unit: int
    moves: tuple[MoveResult, ...]
    route: PathProgress | None = None
    job: JobCompletion | None = None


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
        return (not game.automating_player and turn is not None and turn.turn == game.turn and not turn.defeated
                and not game.players[turn.owner].has_played_current_turn)

    def current(self) -> Unit | None:
        game = self.controller.game
        return next((unit for unit in game.units if unit.id == self.selected
                     and unit.owner == game.human_player and unit.hit_points > 0), None)

    def begin_turn(self) -> Unit | None:
        return self.begin_turn_state()[1]

    def begin_turn_state(self) -> tuple["HumanUnits", Unit | None]:
        """Select once per human turn, after persistent orders have run."""
        if not self.active:
            return self.clear_selection_state(), None
        turn = self.controller.game.turn
        if self._started_turn == turn:
            return self, self.current()
        self = self.clear_selection_state()
        self._started_turn = turn
        return self.next_unit_state()

    def clear_selection(self) -> None:
        self.clear_selection_state()

    def clear_selection_state(self) -> "HumanUnits":
        self.selected = None
        self._waiting.clear()
        return self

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
                self, activated = self._activate_map_unit_state(unit)
                unit = activated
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
        _, unit = self.activate_stack_unit_state(x, y, unit_id)
        return unit

    def activate_stack_unit_state(self, x: int, y: int, unit_id: int) -> tuple["HumanUnits", Unit]:
        unit = next((unit for unit in self.owned_stack(x, y) if unit.id == unit_id), None)
        if not self.active or unit is None:
            raise ValueError('This unit is no longer available on the selected tile')
        return self._activate_map_unit_state(unit)

    def _activate_map_unit(self, unit: Unit) -> None:
        self._activate_map_unit_state(unit)

    def _activate_map_unit_state(self, unit: Unit) -> tuple["HumanUnits", Unit]:
        if not self._can_activate_map_unit(unit):
            raise UnitAlreadyMoved('This unit has already moved.')
        if unit.worker_job is None:
            controller, unit = self._cancel_movement_orders(self.controller.game, unit)
            controller.game = store_moved_unit(controller.game, unit)
            self.controller = controller
        self.selected = unit.id
        return self, unit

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
        _, count = self.set_stack_fortification_state(x, y, fortify=fortify)
        return count

    def set_stack_fortification_state(
        self, x: int, y: int, *, fortify: bool,
    ) -> tuple["HumanUnits", int]:
        if not self.active:
            raise ValueError('Stack orders require your active turn')
        targets = self.stack_fortification_targets(x, y, fortify=fortify)
        game = self.controller.game
        for unit in targets:
            if fortify:
                game, unit = fortify_on_map_state(game, unit)
            else:
                unit = wake_unit_state(unit)
            game = store_moved_unit(game, unit)
        self.controller.game = game
        if fortify:
            if any(unit.id == self.selected for unit in targets):
                updated, _ = self.after_order_state()
                return updated, len(targets)
        else:
            awakened = {unit.id for unit in targets}
            ready = next((unit for unit in self.available_units() if unit.id in awakened), None)
            if ready is not None:
                self.selected = ready.id
        return self, len(targets)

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
        members = [carrier]
        members.extend(unit for unit in game.units if unit.transported_by == carrier.id
                       and unit.owner == carrier.owner and unit.hit_points > 0)
        return tuple(members)

    def select_transport_unit(self, unit_id: int) -> None:
        self.select_transport_unit_state(unit_id)

    def select_transport_unit_state(self, unit_id: int) -> "HumanUnits":
        unit = next((unit for unit in self.transport_roster() if unit.id == unit_id), None)
        if unit is None:
            raise ValueError('This unit is no longer on the selected transport')
        controls, _ = self._activate_map_unit_state(unit)
        return controls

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
        _, message = self.seize_treasure_order(escort)
        return message

    def seize_treasure_order(self, escort: Unit | None = None) -> tuple["HumanUnits", str]:
        selected_escort = self._require() if escort is None else escort
        game = self.controller.game
        if not self.active or selected_escort.owner != game.human_player or selected_escort not in game.units:
            raise ValueError('Select one of your units during your turn')
        game, prize = seize_treasure_state(game, selected_escort)
        if prize is None:
            raise ValueError('This unit has no treasure to seize')
        controller, updated_escort = self._cancel_movement_orders(game, selected_escort)
        game = store_moved_unit(controller.game, updated_escort)
        self.selected = updated_escort.id
        game, delivered = deliver_treasure_state(game, updated_escort, (prize,))
        message = f'{updated_escort.name} seized {prize.name}'
        if delivered is not None:
            message = delivered.notice()
            if delivered.points:
                game, _ = check_victory_point_limit_state(game)
        controller.game = game
        self.controller = controller
        return self, message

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
        _, message = self.apply_transport_order_state(carrier_id)
        return message

    def apply_transport_order_state(self, carrier_id: int | None = None, expected: str = "") -> tuple["HumanUnits", str]:
        unit = self._require()
        game = self.controller.game
        passengers = self._unloading_passengers()
        if passengers and (expected == "" or expected == "Unload"):
            controller = self.controller
            for passenger in passengers:
                controller, passenger = self._cancel_movement_orders(controller.game, passenger)
                passenger.transported_by = None
                controller.game = store_moved_unit(controller.game, passenger)
                self.controller = controller
            game = controller.game
            game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules, game.ownership,
                                                game.visibility, only_owner=unit.owner)
            controller.game = game
            self.controller = controller
            return self, f'Unloaded {len(passengers)} unit(s)'
        options = self.boarding_options()
        if options and (expected == "" or expected == "Load"):
            carrier = options[0] if carrier_id is None else next(
                (candidate for candidate in options if candidate.id == carrier_id), None)
            if carrier is None:
                raise ValueError('This transport is no longer available')
            self.controller.game = board_transport_state(game, unit, carrier)
            self._clear_plan(unit.id)
            return self, f'{unit.name} boarded {carrier.name}'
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
        self._clear_plan(unit.id)

    def _cancel_movement_orders(self, game: GameState, unit: Unit) -> tuple[TurnController, Unit]:
        controller, unit = self._clear_mission_state(game, unit)
        unit.worker_job = None
        unit.worker_progress = 0.0
        return controller, wake_unit_state(unit)

    def _clear_mission_state(self, game: GameState, unit: Unit) -> tuple[TurnController, Unit]:
        game, unit = clear_unit_missions_state(game, unit)
        controller = self.controller
        ai = controller.ai
        plans = ai.plans
        plans.pop(unit.id, None)
        ai.plans = plans
        controller.ai = ai
        controller.game = game
        return controller, unit

    def _clear_plan(self, unit_id: int) -> None:
        controller = self.controller
        ai = controller.ai
        plans = ai.plans
        plans.pop(unit_id, None)
        ai.plans = plans
        controller.ai = ai
        self.controller = controller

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
            raise ValueError(movement_denial_message(resolve_entry(game, unit, tile)) or 'No available route to this tile')
        controller, unit = self._cancel_movement_orders(game, unit)
        unit.goto_destination = (tile.x, tile.y)
        game, unit, result = follow_path_state(controller.game, unit, path, rng=controller.rng)
        unit = self._retain_route(unit, result)
        controller.game = store_moved_unit(game, unit)
        self.controller = controller
        return controller, result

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
        game, unit, result = move_unit_state(game, unit, tile, rng=self.controller.rng)
        controller = self.controller
        controller.game = game
        if result.status in (MoveStatus.MOVED, MoveStatus.COMBAT):
            controller, unit = self._cancel_movement_orders(game, unit)
            if unit.transported_by is not None:
                unit = fortify_unit_state(unit)
            controller.game = store_moved_unit(controller.game, unit)
        self.controller = controller
        return controller, result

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

    def _declare_order_war(self, opponent: int) -> TurnController:
        controller = self.controller
        human = controller.game.human_player
        game, _ = declare_war_state(controller.game, human, opponent, rng=controller.rng)
        controller.game = game
        return controller

    def confirm_war_move(self, request: WarMoveRequest) -> MoveResult:
        _, result = self.confirm_war_move_state(request)
        return result

    def confirm_war_move_state(self, request: WarMoveRequest) -> tuple[TurnController, MoveResult]:
        if self.request_war_move(*request.destination) != request:
            raise ValueError('This movement order has changed')
        self.controller = self._declare_order_war(request.opponent)
        return self.move_step_state(*request.destination)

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
        _, result = self.confirm_war_bombardment_state(request)
        return result

    def confirm_war_bombardment_state(self, request: WarBombardRequest) -> tuple[TurnController, BombardResult]:
        if self.request_war_bombardment(*request.target.point) != request:
            raise ValueError('This bombardment order has changed')
        self.controller = self._declare_order_war(request.opponent)
        return self.bombard_state(*request.target.point)

    def bombard(self, x: int, y: int) -> BombardResult:
        _, result = self.bombard_state(x, y)
        return result

    def bombard_state(self, x: int, y: int) -> tuple[TurnController, BombardResult]:
        unit = self._require()
        controller = self.controller
        tile = controller.game.world.tile_at(x, y)
        if tile is None:
            raise ValueError('Target is outside the map')
        game, result = fire_bombardment_state(controller.game, unit, tile, controller.rng)
        controller.game = game
        self.controller = controller
        return controller, result

    def rebase(self, x: int, y: int) -> AirBase:
        _, base = self.rebase_state(x, y)
        return base

    def rebase_state(self, x: int, y: int) -> tuple[TurnController, AirBase]:
        unit = self._require()
        game = self.controller.game
        tile = game.world.tile_at(x, y)
        if tile is None:
            raise ValueError('Destination is outside the map')
        game, base = rebase_aircraft_state(game, unit, tile)
        self.controller.game = game
        self._clear_plan(unit.id)
        return self.controller, base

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
                     Overlay.FORTRESS, Overlay.MINE, Overlay.IRRIGATION, Overlay.RAILROAD,
                     Overlay.COBBLESTONE_ROAD, Overlay.ROAD):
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
        city = self.joinable_city()
        if city is None:
            raise ValueError('This unit cannot join a city here')
        self.join_city_order()
        return city

    def join_city_order(self) -> tuple[TurnController, City]:
        unit = self._require()
        city = self.joinable_city()
        if city is None:
            raise ValueError('This unit cannot join a city here')
        game, updated_city = join_city_state(self.controller.game, unit, city)
        self.controller.game = game
        return self.controller, updated_city

    def pillage(self) -> str:
        _, message = self.pillage_state()
        return message

    def pillage_state(self) -> tuple[TurnController, str]:
        unit = self._require()
        target = self.pillage_target()
        if target is None:
            raise ValueError('No improvement can be pillaged here')
        controller, unit = self._cancel_movement_orders(self.controller.game, unit)
        unit.movement_remaining = 0.0
        game = store_moved_unit(controller.game, unit)
        tile, improvement = target
        controller.game = damage_improvement_state(game, tile, improvement)
        self.controller = controller
        return controller, f'Pillaged {(improvement.name or "improvement").lower().replace("_", " ")}'

    def upgrade(self) -> str:
        _, message = self.upgrade_state()
        return message

    def upgrade_state(self) -> tuple[TurnController, str]:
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
        controller, unit = self._cancel_movement_orders(game, unit)
        game = controller.game
        unit.prototype = quote.prototype
        if unit.name == source.name:
            unit.name = target.name
        unit.hit_points = max(1, max_hit_points(game, unit) - damage)
        unit.movement_remaining = 0.0
        unit.defensive_bombards_remaining = 0
        player.gold -= quote.gold
        game.players[unit.owner] = player
        game = store_moved_unit(game, unit)
        game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules, game.ownership,
                                            game.visibility, only_owner=unit.owner)
        controller.game = game
        self.controller = controller
        return controller, f'{source.name} upgraded to {target.name} for {quote.gold} gold'

    def skip_state(self) -> TurnController:
        unit = self._require()
        controller, unit = self._cancel_movement_orders(self.controller.game, unit)
        unit = skip_unit_turn(controller.game, unit)
        controller.game = store_moved_unit(controller.game, unit)
        self.controller = controller
        return controller

    def skip(self) -> None:
        self.skip_state()

    def fortify_state(self) -> TurnController:
        unit = self._require()
        if not self.controller.game.scenario.rules.units[unit.prototype].orders & UnitOrder.FORTIFY:
            raise ValueError('This unit cannot fortify')
        game, unit = fortify_on_map_state(self.controller.game, unit)
        self.controller.game = store_moved_unit(game, unit)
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
        self.confirm_stop_work_state(request)

    def confirm_stop_work_state(self, request: StopWorkRequest) -> TurnController:
        if self.request_stop_work() != request:
            raise ValueError('The worker or job changed; choose Stop Work again')
        # Stopping work does not refund movement already spent this turn.
        unit = self._require()
        game, unit = clear_unit_missions_state(self.controller.game, unit)
        unit.worker_job = None
        unit.worker_progress = 0.0
        self.controller.game = store_moved_unit(game, unit)
        self._clear_plan(unit.id)
        return self.controller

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
        _, completion = self.confirm_work_state(request)
        return completion

    def confirm_work_state(self, request: WorkerRequest) -> tuple[TurnController, JobCompletion | None]:
        if self.request_work(request.job) != request:
            raise ValueError('The worker or tile changed; choose this job again')
        return self._start_worker_job(request.job)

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
        return FoundingRequest(unit.id, game.turn, (unit.x, unit.y), next_city_name(game, unit.owner),
                               game.will_found_village(unit.owner))

    def confirm_founding(self, request: FoundingRequest, name: str) -> City:
        _, city = self.confirm_founding_state(request, name)
        return city

    def confirm_founding_state(self, request: FoundingRequest, name: str) -> tuple["HumanUnits", City]:
        unit = self._require()
        if (request.unit != unit.id or request.turn != self.controller.game.turn
                or request.point != (unit.x, unit.y) or not self.can_found()
                or request.is_village != self.controller.game.will_found_village(unit.owner)):
            raise ValueError('The founding order has changed. Choose it again.')
        updated_game, city = found_city_state(self.controller.game, unit, name.strip(), rng=self.controller.rng)
        self.controller.game = updated_game
        self.selected = None
        return self, city

    def _retain_route(self, unit: Unit, result: PathProgress) -> Unit:
        if (result.cancelled or result.stopped is None
                or result.stopped.status != MoveStatus.EXHAUSTED):
            unit.goto_destination = None
        return unit

    def toggle_exploration(self, *, report_move: Callable[[MoveResult], None] = _ignore_move) -> str:
        _, message, order = self.toggle_automation_state("explore")
        for movement in order.moves:
            report_move(movement)
        return message

    def toggle_worker_automation(self, *, report_move: Callable[[MoveResult], None] = _ignore_move,
                                 report_job: Callable[[JobCompletion], None] | None = None) -> str:
        _, message, order = self.toggle_automation_state("automate")
        for movement in order.moves:
            report_move(movement)
        job = order.job
        if job is not None and report_job is not None:
            callback: Callable[[JobCompletion], None] = report_job
            callback(job)
        return message

    def toggle_automation_state(self, action: str) -> tuple["HumanUnits", str, ContinuedOrder]:
        unit = self._require()
        game = self.controller.game
        prototype = game.scenario.rules.units[unit.prototype]
        if action == "explore":
            if unit.exploring:
                controller, unit = self._cancel_movement_orders(game, unit)
                controller.game = store_moved_unit(controller.game, unit)
                self.controller = controller
                return self, "Exploration stopped", ContinuedOrder(unit.id, ())
            if (unit.transported_by is not None or unit.movement_remaining <= EPSILON
                    or not prototype.orders & UnitOrder.EXPLORE):
                raise ValueError("This unit cannot explore now")
            controller, unit = self._cancel_movement_orders(game, unit)
            unit.action = action
            controller.game = store_moved_unit(controller.game, unit)
            self.controller = controller
            controls, order = self.continue_exploration_state(unit)
            current = controls.current()
            message = "Exploring" if current is not None and current.exploring else "Exploration stopped"
            return controls, message, order
        if action != "automate":
            raise ValueError("Unknown automation order")
        if unit.automating:
            controller, unit = self._clear_mission_state(game, unit)
            controller.game = store_moved_unit(controller.game, unit)
            self.controller = controller
            return self, "Worker automation stopped", ContinuedOrder(unit.id, ())
        if (unit.transported_by is not None or not can_automate_worker(prototype)
                or (unit.worker_job is None and unit.movement_remaining <= EPSILON)):
            raise ValueError("This unit cannot start automation now")
        controller, unit = self._clear_mission_state(game, unit)
        unit = wake_unit_state(unit)
        unit.action = action
        controller.game = store_moved_unit(controller.game, unit)
        self.controller = controller
        controls, order = self.continue_automated_work_state(unit)
        current = controls.current()
        message = "Worker automated"
        if current is not None and current.fortified:
            message = "Worker fortified in the capital"
        return controls, message, order

    def _finish_automation(self, game: GameState, unit: Unit) -> "HumanUnits":
        controller, unit = self._clear_mission_state(game, unit)
        controller.game = store_moved_unit(controller.game, unit)
        self.controller = controller
        return self

    def _remember_exploration(self, unit: Unit, plan: ExplorationPlan) -> "HumanUnits":
        controller = self.controller
        ai = controller.ai
        ai.plans[unit.id] = plan
        controller.ai = ai
        self.controller = controller
        return self

    def continue_exploration_state(self, unit: Unit) -> tuple["HumanUnits", ContinuedOrder]:
        game = self.controller.game
        moves: list[MoveResult] = []
        if unit.movement_remaining <= EPSILON:
            return self, ContinuedOrder(unit.id, ())
        plans = self.controller.ai.plans
        plan: ExplorationPlan | None = None
        if unit.id in plans:
            stored = plans[unit.id]
            if isinstance(stored, ExplorationPlan):
                exploration: ExplorationPlan = stored
                target = exploration.path.destination
                knowledge = game.visibility[unit.owner]
                tile = game.world.tile_at(*target)
                if tile is not None and target not in knowledge.known:
                    path = find_path(game, unit, tile)
                    if path.steps:
                        plan = ExplorationPlan(path, exploration.score)
                        knowledge.exploration_targets[unit.id] = target
                        game.visibility[unit.owner] = knowledge
        if plan is None:
            game, plan = plan_exploration_state(game, unit)
        while plan is not None and unit.movement_remaining > EPSILON:
            previous_target = plan.path.destination
            step = advance_exploration_plan(game, unit, plan, rng=None)
            if step.game is not None:
                game = step.game
            if step.unit is not None:
                unit = step.unit
            movement = step.movement
            if movement is not None:
                moves.append(movement)
            if not unit.exploring or (movement is not None and (
                    movement.status not in (MoveStatus.MOVED, MoveStatus.EXHAUSTED)
                    or movement.combat is not None or movement.raid is not None
                    or movement.camp_cleared)):
                controls = self._finish_automation(game, unit)
                return controls, ContinuedOrder(unit.id, tuple(moves))
            self.controller.game = game
            plan = step.plan
            if plan is not None:
                self = self._remember_exploration(unit, plan)
                if movement is not None and movement.status is MoveStatus.EXHAUSTED:
                    return self, ContinuedOrder(unit.id, tuple(moves))
                continue
            self._clear_plan(unit.id)
            if unit.movement_remaining <= EPSILON:
                return self, ContinuedOrder(unit.id, tuple(moves))
            game, plan = plan_exploration_state(game, unit)
            if plan is not None and plan.path.destination == previous_target:
                plan = None
        if plan is None:
            self = self._finish_automation(game, unit)
        return self, ContinuedOrder(unit.id, tuple(moves))

    def continue_automated_work(self, unit: Unit, *, report_move: Callable[[MoveResult], None] = _ignore_move,
                                report_job: Callable[[JobCompletion], None] | None = None) -> None:
        _, order = self.continue_automated_work_state(unit)
        for movement in order.moves:
            report_move(movement)
        job = order.job
        if job is not None and report_job is not None:
            callback: Callable[[JobCompletion], None] = report_job
            callback(job)

    def continue_automated_work_state(self, unit: Unit) -> tuple["HumanUnits", ContinuedOrder]:
        game = self.controller.game
        if unit.transported_by is not None or unit.movement_remaining <= EPSILON:
            return self, ContinuedOrder(unit.id, ())
        plans = self.controller.ai.plans
        previous: AutomatedWorkPlan | None = None
        if unit.id in plans:
            existing = plans[unit.id]
            if isinstance(existing, AutomatedWorkPlan):
                remembered: AutomatedWorkPlan = existing
                previous = remembered
        if unit.worker_job is not None:
            if (previous is None or previous.job != unit.worker_job or previous.path.destination != (unit.x, unit.y)
                    or keep_automated_job(game, unit, previous)):
                return self, ContinuedOrder(unit.id, ())
            cancel_worker_job(unit)
            game = store_moved_unit(game, unit)
            previous = None

        reserved: set[tuple[int, int]] = set()
        for other in game.units:
            if other.id == unit.id or other.owner != unit.owner or other.hit_points <= 0:
                continue
            if other.worker_job is not None:
                reserved.add((other.x, other.y))
            if other.automating and other.id in plans:
                assignment = plans[other.id]
                if isinstance(assignment, AutomatedWorkPlan):
                    reserved.add(assignment.path.destination)
        plan, home = plan_automated_work(game, unit, reserved, previous)
        path = home if plan is None else plan.path
        if path is None or not path.reachable:
            self._clear_plan(unit.id)
            return self, ContinuedOrder(unit.id, ())

        game, unit, progress = follow_path_state(game, unit, path, rng=None)
        self.controller.game = game
        if progress.cancelled or not unit.automating or unit.transported_by is not None:
            controls = self._finish_automation(game, unit)
            return controls, ContinuedOrder(unit.id, progress.moves)
        arrived = (unit.x, unit.y) == path.destination
        completion: JobCompletion | None = None
        if plan is not None:
            if arrived and unit.movement_remaining > EPSILON and can_work(game, unit, plan.job):
                game, unit, completion = assign_worker_job_state(game, unit, plan.job)
            ai = self.controller.ai
            ai.plans[unit.id] = AutomatedWorkPlan(progress.remaining, plan.job, plan.followup)
            self.controller.ai = ai
        else:
            self._clear_plan(unit.id)
            if arrived:
                controller, unit = self._clear_mission_state(game, unit)
                game, unit = fortify_on_map_state(controller.game, unit)
                self.controller = controller
        self.controller.game = store_moved_unit(game, unit)
        return self, ContinuedOrder(unit.id, progress.moves, job=completion)

    def continue_routes(
        self, *, report_automated_move: Callable[[MoveResult], None] = _ignore_move,
        report_automated_job: Callable[[JobCompletion], None] | None = None,
    ) -> tuple[tuple[int, PathProgress], ...]:
        _, orders = self.continue_routes_state()
        routes: list[tuple[int, PathProgress]] = []
        for order in orders:
            if order.route is not None:
                routes.append((order.unit, order.route))
                continue
            for movement in order.moves:
                report_automated_move(movement)
            job = order.job
            if job is not None and report_automated_job is not None:
                callback: Callable[[JobCompletion], None] = report_automated_job
                callback(job)
        return tuple(routes)

    def continue_routes_state(self) -> tuple["HumanUnits", list[ContinuedOrder]]:
        if not self.active:
            raise ValueError('Movement continuation requires your active turn')
        game = self.controller.game
        orders: list[ContinuedOrder] = []
        if self._routes_resumed_turn == game.turn:
            return self, orders
        self._routes_resumed_turn = game.turn
        for original in tuple(game.units):
            unit = next((candidate for candidate in game.units if candidate.id == original.id), None)
            if (unit is None or unit.owner != game.human_player or unit.fortified
                    or unit.movement_remaining <= EPSILON):
                continue
            if unit.exploring:
                self.controller.game = game
                self, order = self.continue_exploration_state(unit)
                orders.append(order)
                game = self.controller.game
                continue
            if unit.automating:
                self.controller.game = game
                self, work = self.continue_automated_work_state(unit)
                orders.append(work)
                game = self.controller.game
                continue
            if unit.goto_destination is None:
                continue
            destination = game.world.tile_at(*unit.goto_destination)
            if destination is None:
                unit.goto_destination = None
                game = store_moved_unit(game, unit)
                continue
            # Replan against current terrain, ownership and visibility each turn.
            path = find_goto_path(game, unit, destination)
            game, moved, result = follow_path_state(game, unit, path, rng=self.controller.rng)
            moved = self._retain_route(moved, result)
            game = store_moved_unit(game, moved)
            orders.append(ContinuedOrder(moved.id, result.moves, result))
        self.controller.game = game
        return self, orders

    def request_disband(self) -> DisbandRequest:
        unit = self._require()
        game = self.controller.game
        if not game.scenario.rules.units[unit.prototype].orders & UnitOrder.DISBAND:
            raise ValueError('This unit cannot be disbanded')
        tile = game.world.tile_at(unit.x, unit.y)
        cargo = tuple(sorted(other.id for other in transported_units(game, unit)
                             if not is_treasure(game, other) or tile is None or is_water(tile)))
        removed = set(cargo)
        removed.add(unit.id)
        survives = regicide_survival_after_removal(game, unit.owner, removed)
        if survives is None:
            survives = (any(city.owner == unit.owner and city.size > 0 for city in game.cities)
                        or any(other.owner == unit.owner and other.id not in removed
                               and game.scenario.rules.units[other.prototype].orders & UnitOrder.BUILD_CITY
                               for other in game.units))
        return DisbandRequest(unit.id, game.turn, (unit.x, unit.y), disband_reward(game, unit),
                              cargo, not survives)

    def confirm_disband(self, request: DisbandRequest) -> RemovalResult:
        _, result = self.confirm_disband_state(request)
        return result

    def confirm_disband_state(self, request: DisbandRequest) -> tuple["HumanUnits", RemovalResult]:
        if self.request_disband() != request:
            raise ValueError('The unit or disband outcome changed; choose Disband again')
        unit = self._require()
        game, result = disband_unit_state(self.controller.game, unit)
        self.controller.game = game
        self.selected = None
        return self, result
