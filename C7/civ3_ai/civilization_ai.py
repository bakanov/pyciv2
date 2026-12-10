"""Top-level nonhuman policy and persistent unit-plan dispatcher.

The decision order is strategy, research, optional trade, unit plans, and finally
budget adjustment. Every action goes through the ordinary rules engine. Plans
are serializable and advance in bounded steps; invalid plans are discarded and
combat or blockage returns control to the dispatcher. A human trade proposal
freezes the session as an event rather than blocking on frontend input.
"""
from dataclasses import dataclass, field
from enum import Enum
from random import Random

from openciv3.air_missions import AirBase, can_rebase, rebase_aircraft, rebase_options
from openciv3.bombardment import BombardKind, BombardResult, bombard_target, can_bombard, fire_bombardment_state
from .combat_ai import CombatPlan, advance_combat_plan_state, plan_camp_attack, plan_combat
from .defender_ai import DefensePlan, advance_defense_plan, defend_in_place, plan_city_defense
from .explorer_ai import ExplorationPlan, advance_exploration_plan, clear_exploration_target, plan_exploration_state
from .economic_ai import adjust_sliders
from .production_ai import ProductionChoice
from openciv3.diplomacy_actions import establish_contact_state
from openciv3.game_state import GameState
from strategy.grid_geometry import distance
from openciv3.pathfinding import EPSILON
from openciv3.players import Player
from openciv3.research import pick_ai_research_state
from openciv3.treasure import is_treasure
from .settler_ai import SettlerStatus, advance_settler, play_escort_state, recruit_escort_state
from .strategic_ai import StrategyUpdate, reevaluate_priorities_state
from .treasure_ai import move_treasure_escorts_state
from openciv3.trading import (
    TradeDeal, execute_deal_state, proposal_values, propose_resource_trade, propose_technology_trade,
)
from openciv3.trade_offer_history import OfferTerms, trade_terms
from openciv3.turn_phases import end_player_movement_state
from openciv3.unit_missions import plan_settler
from openciv3.unit_movement import MoveResult, store_moved_unit
from openciv3.unit_entry import can_defend_on_land
from openciv3.scenario_model import REGICIDE_MODES
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitOrder
from openciv3.unit_turns import skip_unit_turn
from openciv3.units import Unit
from .worker_ai import WorkerPlan, advance_worker_plan, plan_worker
from .war_strategy import WarStrategy
from openciv3.worker_automation import AutomatedWorkPlan
from openciv3.worker_rules import can_work, is_worker_prototype
from openciv3.world import Tile
from openciv3.worker_jobs import JobCompletion


class MissionTask(Enum):
    SETTLER = 'settler'
    ESCORT = 'escort'


UnitPlan = CombatPlan | DefensePlan | ExplorationPlan | WorkerPlan | AutomatedWorkPlan | MissionTask


def _store_unit(game: GameState, unit: Unit) -> GameState:
    index = next((index for index, candidate in enumerate(game.units) if candidate.id == unit.id), None)
    if index is not None:
        game.units[index] = unit
    return game


def _record_defense_destination(game: GameState, unit: Unit, plan: DefensePlan | None) -> GameState:
    unit.defender_destination = plan.path.destination if plan is not None else None
    return _store_unit(game, unit)


@dataclass(frozen=True)
class AIUnitTurn:
    unit: int
    moves: tuple[MoveResult, ...]
    bombing: BombardResult | None = None
    rebase: AirBase | None = None


@dataclass(frozen=True)
class AITradePause:
    offer: TradeDeal

    def terms(self, game: GameState) -> OfferTerms:
        return trade_terms(game, self.offer)


@dataclass
class _TradeSession:
    game: GameState
    owner: int
    turn: int
    rng: Random
    next_recipient: int = 0
    pending: AITradePause | None = None
    automated_human: bool = False
    agreed: bool = False


def _play_aircraft(game: GameState, unit: Unit, rng: Random) -> tuple[GameState, AIUnitTurn]:
    prototype = game.scenario.rules.units[unit.prototype]
    origin = game.world.tile_at(unit.x, unit.y)
    assert origin is not None
    if prototype.orders & UnitOrder.BOMBING and can_bombard(game, unit):
        opponents = {player.civilization for player in game.players
                     if game.diplomacy.at_war(unit.owner, player.civilization)}
        points = {(city.x, city.y) for city in game.cities if city.owner in opponents}
        points.update((enemy.x, enemy.y) for enemy in game.units
                      if enemy.owner in opponents and enemy.transported_by is None)
        visible = game.visibility[unit.owner].visible
        targets = [tile for point in points & visible if (tile := game.world.tile_at(*point)) is not None]
        candidates = []
        for tile in targets:
            target = bombard_target(game, unit, tile, require_war=True)
            if target is not None:
                priority = target.kind != BombardKind.UNIT, distance(game.world, origin, tile), tile.y, tile.x
                candidates.append((priority, tile))
        if candidates:
            _, tile = min(candidates, key=lambda candidate: candidate[0])
            game, result = fire_bombardment_state(game, unit, tile, rng, require_war=True)
            return game, AIUnitTurn(unit.id, (), bombing=result)
        if targets and can_rebase(game, unit):
            base = _forward_airbase(game, unit, origin, targets)
            if base is not None:
                return game, AIUnitTurn(unit.id, (), rebase=rebase_aircraft(game, unit, base))
    unit = skip_unit_turn(game, unit)
    game = store_moved_unit(game, unit)
    return game, AIUnitTurn(unit.id, ())


def _forward_airbase(game: GameState, unit: Unit, origin: Tile, targets: list[Tile]) -> Tile | None:
    bases = rebase_options(game, unit)
    if not bases:
        return None
    targets = [tile for tile in targets if bombard_target(game, unit, tile, require_war=True,
                                                         check_range=False) is not None]
    if not targets:
        return None
    radius = game.scenario.rules.units[unit.prototype].bombardment_range

    def airbase_score(base: Tile) -> tuple[int, int]:
        distances = [distance(game.world, base, target) for target in targets]
        return sum(0 < gap <= radius for gap in distances), -min(distances)

    current = airbase_score(origin)
    best = max(bases,
               key=lambda option: (airbase_score(option[0]), option[1].carrier is None,
                                   -distance(game.world, origin, option[0]), -option[0].y, -option[0].x))
    return best[0] if airbase_score(best[0]) > current else None


@dataclass
class CivilizationAI:
    plans: dict[int, UnitPlan] = field(default_factory=dict)
    strategy_updates: dict[int, StrategyUpdate] = field(default_factory=dict)
    _trade_session: _TradeSession | None = field(default=None, init=False, repr=False)
    last_game: GameState | None = field(default=None, init=False, repr=False)
    last_completed_jobs: list[JobCompletion] = field(default_factory=list, init=False, repr=False)
    last_step: str = field(default="", init=False, repr=False)
    last_unit: Unit | None = field(default=None, init=False, repr=False)

    @property
    def pending_trade(self) -> AITradePause | None:
        return self._trade_session.pending if self._trade_session is not None else None

    @property
    def pending_trade_agreed(self) -> bool:
        return self._trade_session is not None and self._trade_session.agreed

    def evaluate_strategy(self, game: GameState, player: Player, *, rng: Random,
                          automated_human: bool) -> tuple[GameState, Player, StrategyUpdate | None]:
        return reevaluate_priorities_state(game, player, rng=rng, automated_human=automated_human)

    def take_treaty_offer(self) -> AITradePause | None:
        return None

    def war_strategy_for(self, game: GameState, owner: int) -> WarStrategy | None:
        return None

    def production_commitments(self) -> dict[int, ProductionChoice]:
        return {}

    def production_results(self, completed: tuple[tuple[int, str, int], ...], cuts: tuple[int, ...]) -> None:
        pass

    def observe_round(self, game: GameState) -> None:
        pass

    def uses_robust_policy(self, game: GameState, owner: int) -> bool:
        return False

    def robust_owners(self, game: GameState) -> frozenset[int]:
        return frozenset()

    def treasury_reserve(self, game: GameState, owner: int) -> int | None:
        return None

    def plan_war_attack(self, game: GameState, unit: Unit) -> CombatPlan | None:
        return plan_combat(game, unit)

    def play_turn(self, game: GameState, owner: int, *, rng: Random,
                  automated_human: bool = False) -> tuple[AIUnitTurn, ...] | AITradePause:
        """Run a turn, returning a human offer when diplomacy needs a response."""
        self.last_game = None
        if self._trade_session is not None:
            raise ValueError('Respond to the pending trade before starting another AI turn')
        player = game.players[owner]
        if ((game.is_human_controlled(player) and not automated_human) or player.barbarian or not player.included
                or player.defeated or player.has_played_current_turn):
            raise ValueError('AI turn requires an active civilization with an unfinished phase')
        game, player, update = self.evaluate_strategy(game, player, rng=rng, automated_human=automated_human)
        if update is not None:
            self.strategy_updates[owner] = update
        game, player = pick_ai_research_state(game, player, automated_human=automated_human)
        game.players[owner] = player
        treaty = self.take_treaty_offer()
        if treaty is not None:
            self._trade_session = _TradeSession(game, owner, game.turn, rng, automated_human=automated_human,
                                                pending=treaty)
            return treaty
        if rng.randrange(100) < 25:
            self._trade_session = _TradeSession(game, owner, game.turn, rng, automated_human=automated_human)
            return self._continue_trading()
        return self._finish_turn(game, owner, rng, automated_human=automated_human)

    def _finish_turn(self, game: GameState, owner: int, rng: Random,
                     *, automated_human: bool = False) -> tuple[AIUnitTurn, ...]:
        reports = self.play_movement(game, owner, rng=rng, automated_human=automated_human)
        updated_game = self.last_game
        assert updated_game is not None
        self.last_game = adjust_sliders(updated_game, updated_game.players[owner], automated_human=automated_human,
                                        reserve_gold=self.treasury_reserve(updated_game, owner),
                                        recovery=self.uses_robust_policy(updated_game, owner))
        return reports

    def _continue_trading(self) -> tuple[AIUnitTurn, ...] | AITradePause:
        session = self._trade_session
        assert session is not None
        while session.next_recipient < len(session.game.players):
            other = session.next_recipient
            session.next_recipient += 1
            offer = propose_technology_trade(session.game, session.owner, other)
            if offer is None:
                offer = propose_resource_trade(session.game, session.owner, other)
            if offer is None:
                continue
            if other != session.owner and session.game.is_human_controlled(session.game.players[other]):
                session.pending = AITradePause(offer)
                self._trade_session = session
                return session.pending
            session.game = self._execute_ai_trade(session.game, offer)
        self._trade_session = None
        return self._finish_turn(session.game, session.owner, session.rng,
                                 automated_human=session.automated_human)

    def _execute_ai_trade(self, game: GameState, deal: TradeDeal) -> GameState:
        return execute_deal_state(game, deal)

    def _active_trade_session(self, game: GameState) -> _TradeSession:
        session = self._trade_session
        if session is None or session.pending is None:
            raise ValueError('No human trade offer is pending in the AI trade session')
        if session.game.seed != game.seed:
            raise ValueError('Trade response belongs to a different game or turn (seed mismatch)')
        if session.turn != game.turn:
            raise ValueError('Trade response belongs to a different game or turn')
        if game.players[session.owner].has_played_current_turn:
            raise ValueError('Trade response belongs to a different game or turn (completed civilization phase)')
        return session

    def accepts_trade_peace(self, game: GameState, deal: TradeDeal) -> bool:
        return True

    def agree_to_trade(self, game: GameState, *, counteroffer: TradeDeal | None = None) -> GameState:
        session = self._active_trade_session(game)
        if session.agreed:
            raise ValueError('This trade agreement has already been accepted')
        assert session.pending is not None
        original = session.pending.offer
        if counteroffer is not None:
            if (counteroffer.proposer, counteroffer.recipient) != (original.recipient, original.proposer):
                raise ValueError('This counteroffer does not match the pending negotiation')
            offered, requested = proposal_values(game, counteroffer)
            if offered < requested:
                raise ValueError(f'They value your offer at {offered} gold and want {requested} gold in return.')
            if counteroffer.gives.peace and not self.accepts_trade_peace(game, counteroffer):
                raise ValueError('Their leader would rather continue the war.')
        game = execute_deal_state(game, counteroffer if counteroffer is not None else original)
        session.game = game
        session.agreed = True
        self._trade_session = session
        return game

    def respond_to_trade(self, game: GameState, *, accept: bool) -> tuple[AIUnitTurn, ...] | AITradePause:
        """Close negotiations, applying the pending offer when requested."""
        if accept:
            game = self.agree_to_trade(game)
        session = self._active_trade_session(game)
        session.game = game
        session.agreed = False
        session.pending = None
        self._trade_session = session
        return self._continue_trading()

    def _clear(self, game: GameState, unit: Unit) -> tuple[GameState, Unit]:
        self.plans.pop(unit.id, None)
        unit.defender_destination = None
        game = _store_unit(game, unit)
        return clear_exploration_target(game, unit), unit

    def choose_plan(self, game: GameState, unit: Unit) -> UnitPlan | None:
        _, plan = self.choose_plan_state(game, unit)
        return plan

    def choose_plan_state(self, game: GameState, unit: Unit) -> tuple[GameState, UnitPlan | None]:
        kind = game.scenario.rules.units[unit.prototype]
        if game.scenario.options.victory_flags & REGICIDE_MODES and kind.abilities & UnitAbility.KING:
            defense = plan_city_defense(game, unit, 2**31 - 1)
            plan = defense if defense is not None else defend_in_place(unit)
            return _record_defense_destination(game, unit, plan), plan
        if kind.orders & UnitOrder.BUILD_CITY:
            if unit.settler_mission is None:
                unit.settler_mission = plan_settler(game, unit)
                game = _store_unit(game, unit)
            return game, MissionTask.SETTLER
        if is_worker_prototype(kind):
            return game, plan_worker(game, unit)
        if unit.escorting is not None:
            return game, MissionTask.ESCORT
        if kind.domain == UnitDomain.SEA and (naval_attack := plan_combat(game, unit)) is not None:
            return game, naval_attack
        point = unit.x, unit.y
        if (can_defend_on_land(game, unit)
                and any(city.owner == unit.owner and (city.x, city.y) == point for city in game.cities)
                and not any(other.id != unit.id and other.owner == unit.owner
                            and (other.x, other.y) == point and other.escorting is None
                            and can_defend_on_land(game, other) for other in game.units)):
            place = defend_in_place(unit)
            return _record_defense_destination(game, unit, place), place
        unit, recruited = recruit_escort_state(game, unit)
        if recruited is not None:
            game = _store_unit(game, recruited)
            game = _store_unit(game, unit)
            return game, MissionTask.ESCORT
        camp_attack = plan_camp_attack(game, unit)
        if camp_attack is not None:
            return game, camp_attack
        if kind.name == 'Catapult':
            place = defend_in_place(unit)
            return _record_defense_destination(game, unit, place), place
        war = any(player.included and not player.barbarian and not player.defeated
                  and game.diplomacy.at_war(unit.owner, player.civilization) for player in game.players)
        if war:
            defense = plan_city_defense(game, unit, 3 if kind.attack >= kind.defense else 2**31 - 1)
            game = _record_defense_destination(game, unit, defense)
            if defense is not None:
                return game, defense
            combat = self.plan_war_attack(game, unit)
            if combat is not None:
                return game, combat
        else:
            land = kind.domain == UnitDomain.LAND
            explorers = sum(isinstance(self.plans.get(other.id), ExplorationPlan)
                and (game.scenario.rules.units[other.prototype].domain == UnitDomain.LAND) == land
                for other in game.units if other.owner == unit.owner)
            if explorers < (10 if land else 4):
                game, exploration = plan_exploration_state(game, unit)
                if exploration is not None:
                    return game, exploration
        plan = plan_city_defense(game, unit, 2**31 - 1) or defend_in_place(unit)
        return _record_defense_destination(game, unit, plan), plan

    def _step(self, game: GameState, unit: Unit, plan: UnitPlan, rng: Random) -> tuple[GameState, UnitPlan | None, tuple[MoveResult, ...]]:
        game, next_plan, moves = self._step_without_contacts(game, unit, plan, rng)
        for movement in moves:
            for contact in movement.contacts:
                game = establish_contact_state(game, unit.owner, contact)
        return game, next_plan, moves

    def _step_without_contacts(self, game: GameState, unit: Unit, plan: UnitPlan,
                               rng: Random) -> tuple[GameState, UnitPlan | None, tuple[MoveResult, ...]]:
        self.last_unit = None
        if isinstance(plan, CombatPlan):
            game, combat = advance_combat_plan_state(game, unit, plan, rng=rng)
            self.last_unit = combat.unit
            return game, combat.plan, () if combat.movement is None else (combat.movement,)
        if isinstance(plan, DefensePlan):
            defense = advance_defense_plan(game, unit, plan, rng=rng)
            self.last_unit = defense.unit
            if defense.game is not None:
                game = defense.game
            return game, defense.plan, () if defense.movement is None else (defense.movement,)
        if isinstance(plan, ExplorationPlan):
            exploration = advance_exploration_plan(game, unit, plan, rng=rng)
            self.last_unit = exploration.unit
            if exploration.game is not None:
                game = exploration.game
            return game, exploration.plan, () if exploration.movement is None else (exploration.movement,)
        if isinstance(plan, WorkerPlan):
            worker = advance_worker_plan(game, unit, plan, rng=rng)
            self.last_unit = worker.unit
            if worker.completion is not None:
                self.last_completed_jobs.append(worker.completion)
            if worker.game is not None:
                game = worker.game
            return game, worker.plan, () if worker.movement is None else (worker.movement,)
        if isinstance(plan, AutomatedWorkPlan):
            return game, None, ()
        if plan == MissionTask.SETTLER:
            settler = advance_settler(game, unit, rng=rng, recovery=self.uses_robust_policy(game, unit.owner))
            self.last_step = settler.status.name
            self.last_unit = settler.settler
            if settler.game is not None:
                game = settler.game
            done = settler.status in (SettlerStatus.REPLAN, SettlerStatus.FOUNDED, SettlerStatus.REMOVED)
            return game, None if done else plan, () if settler.movement is None else (settler.movement,)
        game, unit, escort_settler, moves = play_escort_state(game, unit, rng=rng,
                                                             recovery=self.uses_robust_policy(game, unit.owner))
        game = _store_unit(game, escort_settler)
        self.last_unit = unit
        return game, plan if unit.escorting is not None else None, moves

    def play_movement(self, game: GameState, owner: int, *, rng: Random,
                      automated_human: bool = False, held_units: frozenset[int] = frozenset()) -> tuple[AIUnitTurn, ...]:
        if self._trade_session is not None:
            raise ValueError('Respond to the pending trade before movement')
        player = game.players[owner]
        if ((game.is_human_controlled(player) and not automated_human) or player.barbarian
                or not player.included or player.defeated):
            raise ValueError('Civilization movement requires an active nonhuman civilization')
        if player.has_played_current_turn:
            raise ValueError('Civilization movement phase already ended')
        self.last_completed_jobs.clear()
        live = {unit.id for unit in game.units if unit.transported_by is None and not is_treasure(game, unit)}
        self.plans = {index: plan for index, plan in self.plans.items() if index in live}
        game, treasure_moves = move_treasure_escorts_state(game, owner, rng)
        for unit in game.units:
            if unit.id in treasure_moves:
                game, unit = self._clear(game, unit)
        units: list[Unit] = []
        for unit in game.units:
            if unit.owner != owner or unit.id in held_units or unit.id in treasure_moves or is_treasure(game, unit):
                continue
            if unit.transported_by is not None and game.scenario.rules.units[unit.prototype].domain != UnitDomain.AIR:
                continue
            if unit.worker_job is not None:
                # Active crews contribute at the end of movement, even if an AI plan still has a destination.
                if can_work(game, unit, unit.worker_job):
                    continue
                unit.worker_job = None
                unit.worker_progress = 0.0
                game = _store_unit(game, unit)
            units.append(unit)
        # Assign settler goals before choosing other units' orders. Defenders
        # act first and can escort once their city's garrison is covered.
        for index, unit in enumerate(units):
            if (unit.transported_by is None and unit.settler_mission is None
                    and game.scenario.rules.units[unit.prototype].orders & UnitOrder.BUILD_CITY):
                unit.settler_mission = plan_settler(game, unit)
                units[index] = unit
                game = _store_unit(game, unit)
        waiting = {(unit.x, unit.y) for unit in units if unit.settler_mission is not None
                   and unit.settler_mission.goal == 'build_city' and unit.settler_mission.escort is None}
        for index, unit in enumerate(units):
            if unit.transported_by is None and (unit.x, unit.y) in waiting:
                unit.fortified = False
                game, unit = self._clear(game, unit)
                units[index] = unit
        def order(unit: Unit) -> int:
            kind = game.scenario.rules.units[unit.prototype]
            return 1 if kind.orders & UnitOrder.BUILD_CITY else 2 if is_worker_prototype(kind) else 0
        reports = [AIUnitTurn(unit_id, tuple(moves)) for unit_id, moves in treasure_moves.items()]
        for scheduled in sorted(units, key=order):
            current = next((other for other in game.units if other.id == scheduled.id), None)
            if current is None:
                continue
            unit = current
            kind = game.scenario.rules.units[unit.prototype]
            domain = kind.domain
            if domain == UnitDomain.AIR:
                game, unit = self._clear(game, unit)
                if unit.movement_remaining > EPSILON:
                    game, air_report = _play_aircraft(game, unit, rng)
                    reports.append(air_report)
                continue
            if unit.transported_by is not None:
                continue
            if (domain == UnitDomain.SEA and unit.movement_remaining > EPSILON
                    and (unit.fortified or isinstance(self.plans.get(unit.id), ExplorationPlan))):
                naval_attack = plan_combat(game, unit)
                if naval_attack is not None:
                    unit.fortified = False
                    game, unit = self._clear(game, unit)
                    self.plans[unit.id] = naval_attack
            if unit.fortified:
                # Older Python saves can contain workers fortified by the idle AI.
                # Resume work for AI players as soon as a valid job appears.
                if player.human or not is_worker_prototype(kind) or unit.movement_remaining <= EPSILON:
                    continue
                worker = plan_worker(game, unit)
                if worker is None:
                    continue
                unit.fortified = False
                game, unit = self._clear(game, unit)
                self.plans[unit.id] = worker
            moves: list[MoveResult] = []
            for _ in range(2):
                plan: UnitPlan | None = None
                if unit.id in self.plans:
                    plan = self.plans[unit.id]
                else:
                    game, plan = self.choose_plan_state(game, unit)
                    unit = next(other for other in game.units if other.id == unit.id)
                if plan is None:
                    break
                self.plans[unit.id] = plan
                while unit.movement_remaining > EPSILON and not unit.fortified and unit.transported_by is None:
                    before = (unit.x, unit.y, unit.movement_remaining, unit.worker_job, unit.fortified)
                    step_game, remaining, step_moves = self._step(game, unit, plan, rng)
                    game = step_game
                    if self.last_unit is not None:
                        unit = self.last_unit
                    game = _store_unit(game, unit)
                    moves.extend(step_moves)
                    if remaining is None or unit.transported_by is not None:
                        game, unit = self._clear(game, unit)
                        break
                    plan = remaining
                    self.plans[unit.id] = plan
                    if before == (unit.x, unit.y, unit.movement_remaining, unit.worker_job, unit.fortified):
                        game, unit = self._clear(game, unit)
                        break
                if not any(other.id == unit.id for other in game.units) or unit.fortified or unit.id in self.plans:
                    break
            reports.append(AIUnitTurn(unit.id, tuple(moves)))
        game, movement_end = end_player_movement_state(game, owner, rng=rng)
        self.last_completed_jobs.extend(movement_end.jobs)
        self.last_game = game
        return tuple(reports)
