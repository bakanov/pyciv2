"""Resumable player/round sequencing for a future Godot gameplay controller.

Each advance processes at most one AI player or one economic round, allowing
UI callers to render updates between phases and show victory declarations.
"""
from dataclasses import dataclass, field, replace
from random import Random

from civ3_ai.barbarian_ai import BarbarianTurn, play_barbarian_turn_state
from civ3_ai.civilization_ai import AITradePause, AIUnitTurn, CivilizationAI
from civ3_ai.strategic_ai import StrategyUpdate
from .city_governor import govern_human_cities_state
from .diplomacy_actions import WarDeclaration
from .game_state import GameState
from .human_production import select_starting_human_production, uses_human_production
from .deal_lifecycle import expire_deals_state
from .trade_offer_history import TradeOfferHistory
from .trading import TradeDeal
from .turn_phases import MovementEnd, PlayerRound, advance_economic_round_state, end_player_movement_state
from .victory import VictoryResult, check_victory_state, launch_spaceship_state
from .worker_jobs import JobCompletion


@dataclass(frozen=True)
class HumanTurn:
    owner: int
    turn: int
    defeated: bool


@dataclass(frozen=True)
class CivilizationMoved:
    owner: int
    units: tuple[AIUnitTurn, ...]
    declaration: WarDeclaration | None = None
    jobs: tuple[JobCompletion, ...] = ()


@dataclass(frozen=True)
class BarbariansMoved:
    units: tuple[BarbarianTurn, ...]


@dataclass(frozen=True)
class RoundAdvanced:
    turn: int
    year: int
    players: tuple[PlayerRound, ...]
    victory: VictoryResult | None = None


TurnEvent = HumanTurn | CivilizationMoved | BarbariansMoved | RoundAdvanced | AITradePause


def new_declaration(previous: StrategyUpdate | None, current: StrategyUpdate | None) -> WarDeclaration | None:
    if current is None or current.declaration is None:
        return None
    return current.declaration if previous is None or previous.declaration != current.declaration else None


@dataclass
class TurnController:
    game: GameState
    rng: Random
    ai: CivilizationAI = field(default_factory=CivilizationAI)
    offer_history: TradeOfferHistory = field(default_factory=TradeOfferHistory)
    _human_turn: HumanTurn | None = field(default=None, init=False)
    _pending_declaration: WarDeclaration | None = field(default=None, init=False, repr=False)

    @property
    def human_turn(self) -> HumanTurn | None:
        turn = self._human_turn
        if turn is not None and self.game.players[turn.owner].defeated != turn.defeated:
            turn = replace(turn, defeated=self.game.players[turn.owner].defeated)
            self._human_turn = turn
        return turn

    @property
    def pending_declaration(self) -> WarDeclaration | None:
        return self._pending_declaration

    def advance(self) -> TurnEvent:
        game = self.game
        human = game.players[game.human_player]
        if not human.human or not human.included:
            raise ValueError('Turn controller requires an included human player')
        pending = self.ai.pending_trade
        if pending is not None:
            return pending
        waiting = self.human_turn
        if waiting is not None:
            if waiting.turn != game.turn or human.has_played_current_turn:
                raise ValueError('Human turn changed outside the controller')
            return waiting
        # Observing keeps the civilizations in scenario order before the barbarians.
        ordered = sorted(game.players_in_order(), key=lambda player: (player.barbarian, not game.is_human_controlled(player)))
        for player in ordered:
            if not player.included or player.has_played_current_turn:
                continue
            if player.defeated and player.civilization != game.human_player:
                continue
            if game.turn == 0 and player.sits_out_first_turn:
                continue
            if not player.barbarian:
                game = expire_deals_state(game, player.civilization)[0]
            if player.civilization == game.human_player:
                if game.is_human_controlled(player) and not player.defeated:
                    game = govern_human_cities_state(game, player.civilization)
                    if game.turn == 0 and uses_human_production(game, player.civilization):
                        game = select_starting_human_production(game, player.civilization)
                self.game = game
                self._human_turn = HumanTurn(player.civilization, game.turn, player.defeated)
                return self._human_turn
            if player.barbarian:
                game, barbarian_reports = play_barbarian_turn_state(game, rng=self.rng)
                self.game = game
                return BarbariansMoved(barbarian_reports)
            owner = player.civilization
            previous = self.ai.strategy_updates.get(owner)
            result = self.ai.play_turn(game, owner, rng=self.rng)
            if self.ai.last_game is not None:
                self.game = self.ai.last_game
                game = self.game
            declaration = new_declaration(previous, self.ai.strategy_updates.get(owner))
            if isinstance(result, AITradePause):
                self._pending_declaration = declaration
                return self._screen_trade(result)
            return CivilizationMoved(owner, result, declaration, tuple(self.ai.last_completed_jobs))
        strategies = None
        if game.diplomacy.experimental:
            strategies = {player.civilization: strategy for player in game.players
                          if (strategy := self.ai.war_strategy_for(game, player.civilization)) is not None}
        commitments = self.ai.production_commitments() if game.diplomacy.experimental else None
        recovery = self.ai.robust_owners(game) if game.diplomacy.experimental else frozenset()
        if (game.turn == 0 and human.sits_out_first_turn and not human.defeated
                and uses_human_production(game, human.civilization)):
            game = select_starting_human_production(game, human.civilization)
        game, reports = advance_economic_round_state(game, rng=self.rng, war_strategies=strategies,
                                                     production_commitments=commitments, recovery_owners=recovery)
        if game.diplomacy.experimental:
            self.ai.production_results(tuple(step for report in reports for step in report.completed_production),
                                       tuple(report.owner for report in reports if report.treasury.emergency_cuts))
        game, victory = check_victory_state(game)
        if game.diplomacy.experimental:
            self.ai.observe_round(game)
        self.game = game
        return RoundAdvanced(game.turn, game.year, reports, victory)

    def launch_human_spaceship(self, *, turn: int) -> VictoryResult:
        _, victory = self.launch_human_spaceship_state(turn=turn)
        return victory

    def launch_human_spaceship_state(self, *, turn: int) -> tuple["TurnController", VictoryResult]:
        waiting = self.human_turn
        if self.game.automating_player or waiting is None or waiting.turn != turn or self.game.turn != turn:
            raise ValueError('A spaceship can only launch during your turn')
        game, victory = launch_spaceship_state(self.game, waiting.owner)
        self.game = game
        return self, victory

    def end_human_turn(self, *, turn: int) -> MovementEnd:
        """Require the presented turn token so duplicate UI commands cannot skip turns."""
        waiting = self._human_turn
        if waiting is None or turn != waiting.turn or turn != self.game.turn:
            raise ValueError('No matching human turn is waiting to end')
        updated_game, completed = end_player_movement_state(self.game, waiting.owner, rng=self.rng)
        self.game = updated_game
        self._human_turn = None
        return completed

    def autoplay_human_turn(self, *, turn: int) -> tuple[AIUnitTurn, ...]:
        """Let the decision engine finish the active human phase explicitly."""
        waiting = self._human_turn
        if waiting is None or waiting.defeated or turn != waiting.turn or turn != self.game.turn:
            raise ValueError('No matching human turn is waiting for automation')
        result = self.ai.play_turn(self.game, waiting.owner, rng=self.rng, automated_human=True)
        if self.ai.last_game is not None:
            self.game = self.ai.last_game
        if isinstance(result, AITradePause):
            raise RuntimeError('Automated human produced an unexpected trade pause')
        self._human_turn = None
        return result

    def agree_to_trade(self, *, counteroffer: TradeDeal | None = None) -> "TurnController":
        """Apply the agreement and return the controller with the AI turn still paused."""
        self.game = self.ai.agree_to_trade(self.game, counteroffer=counteroffer)
        return self

    def _screen_trade(self, event: AITradePause) -> CivilizationMoved | AITradePause:
        while True:
            terms = event.terms(self.game)
            if not self.offer_history.suppresses(self.game.turn, terms):
                return event
            self.offer_history.note(self.game, event.offer.proposer, terms)
            result = self._respond_to_trade(event, accept=False)
            if not isinstance(result, AITradePause):
                return result
            event = result

    def respond_to_trade(self, *, accept: bool, remember_decline: bool = True) -> CivilizationMoved | AITradePause:
        pending = self.ai.pending_trade
        if pending is None:
            raise ValueError('No human trade offer is pending in the turn controller')
        turn = self.game.turn
        declined = (pending.terms(self.game)
                    if remember_decline and not accept and not self.ai.pending_trade_agreed else None)
        result = self._respond_to_trade(pending, accept=accept)
        if declined is not None:
            self.offer_history.decline(turn, declined)
        return self._screen_trade(result) if isinstance(result, AITradePause) else result

    def _respond_to_trade(self, pending: AITradePause, *, accept: bool) -> CivilizationMoved | AITradePause:
        owner = pending.offer.proposer
        result = self.ai.respond_to_trade(self.game, accept=accept)
        if isinstance(result, AITradePause):
            return result
        declaration = self._pending_declaration
        self._pending_declaration = None
        if self.ai.last_game is not None:
            self.game = self.ai.last_game
        return CivilizationMoved(owner, result, declaration, tuple(self.ai.last_completed_jobs))
