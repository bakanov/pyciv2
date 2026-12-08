"""Use war calculator results for the AI roster and record its reviews."""
from dataclasses import dataclass, field
import subprocess
from typing import Any

from openciv3.extended_deals import ExtendedDeal
from openciv3.game_state import GameState
from openciv3.trading import TradeDeal

from .decision_noise import decision_jitter
from .strategic_offer import StrategicOffer
from .war_calculator import WarCalculator, war_forecast_input


def war_forecaster_seats(game: GameState) -> frozenset[int]:
    seats = [p.civilization for p in game.players if p.included and not p.barbarian
             and not game.is_human_controlled(p)]
    seats.sort(key=lambda owner: (decision_jitter(game, owner, 'war forecast seat', (), 1.0, turn=0), owner))
    return frozenset(seats[:len(seats) // 5])


@dataclass(frozen=True)
class WarReview:
    turn: int
    rival: int
    peace: ExtendedDeal | TradeDeal | None
    result: dict[str, Any] | None


@dataclass
class WarForecaster:
    calculator: WarCalculator
    seats: frozenset[int]
    reviews: dict[int, list[WarReview]] = field(default_factory=dict)
    last_error: str = ''

    @classmethod
    def discover(cls, game: GameState) -> 'WarForecaster | None':
        seats = war_forecaster_seats(game)
        if not seats:
            return None
        calculator = WarCalculator.discover()
        return cls(calculator, seats) if calculator is not None else None

    def approve(self, game: GameState, owner: int, rival: int, peace: ExtendedDeal | TradeDeal | None = None) -> bool:
        if owner not in self.seats or game.is_human_controlled(game.players[owner]):
            return True
        result = None
        try:
            request = war_forecast_input(game, owner, rival, peace)
            if request is not None:
                result = self.calculator.run(request)
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
            self.last_error = error.stderr.strip()[:400] if isinstance(error, subprocess.CalledProcessError) else str(error)
        history = self.reviews.setdefault(owner, [])
        history.append(WarReview(game.turn, rival, peace, result))
        del history[:-12]
        return result is None or result['recommend'] is not False

    def choose(self, game: GameState, owner: int, preferred: StrategicOffer,
               alternatives: list[StrategicOffer]) -> StrategicOffer | None:
        def approves(action: StrategicOffer) -> bool:
            if action.war is not None:
                return self.approve(game, owner, action.war)
            peace = action.treaty
            if peace is not None and peace.kind == 'peace':
                return (self.approve(game, owner, peace.recipient, peace)
                        and self.approve(game, peace.recipient, owner, peace))
            return True

        if approves(preferred):
            return preferred
        reviews = 1
        for choice in sorted(alternatives, key=lambda offer: (-offer.score, offer.treaty is None)):
            if choice.key == preferred.key:
                continue
            if choice.kind in ('war', 'peace'):
                if reviews >= 3:
                    continue
                reviews += 1
            if approves(choice):
                return choice
        return None
