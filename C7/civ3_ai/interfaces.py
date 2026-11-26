"""Public contract for the replaceable nonhuman turn-decision engine."""
from random import Random
from typing import Protocol

from openciv3.game_state import GameState

from .civilization_ai import AITradePause, AIUnitTurn


class TurnDecisionEngine(Protocol):
    """A resumable policy invoked by the rules engine, never by a renderer."""

    @property
    def pending_trade(self) -> AITradePause | None: ...

    def play_turn(self, game: GameState, owner: int, *, rng: Random) -> tuple[AIUnitTurn, ...] | AITradePause:
        """Choose and apply decisions through the same rules used by humans."""
        ...

    def respond_to_trade(self, game: GameState, *, accept: bool) -> tuple[AIUnitTurn, ...] | AITradePause:
        """Resume after a human answers a proposal."""
        ...
