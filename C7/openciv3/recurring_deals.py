"""Typed recurring diplomatic agreements and directional accounting.

This model is independent of game/save state so schema migration can be explicit.
"""
from dataclasses import dataclass, replace
from enum import Enum
from collections.abc import Iterable

STANDARD_DEAL_TURNS = 20

class DealType(Enum):
    DIPLOMATIC_AGREEMENT = 'diplomatic_agreement'
    ALLIANCE = 'alliance'
    EMBARGO = 'embargo'
    MAP = 'map'
    COMMUNICATION = 'communication'
    RESOURCE = 'resource'
    LUXURY = 'luxury'
    GOLD = 'gold'
    TECHNOLOGY = 'technology'
    CITY = 'city'
    UNIT = 'unit'


class DealKind(Enum):
    PEACE = 'peace'
    MUTUAL_PROTECTION = 'mutual_protection'
    DEFENSIVE_PACT = 'defensive_pact'
    NON_AGGRESSION = 'non_aggression'
    ACCESS_GRANT = 'access_grant'
    RIGHT_OF_PASSAGE = 'right_of_passage'
    MILITARY_ALLIANCE = 'military_alliance'
    TRADE_EMBARGO = 'trade_embargo'
    GOLD_PER_TURN = 'gold_per_turn'
    RESOURCE_PER_TURN = 'resource_per_turn'
    LUXURY_PER_TURN = 'luxury_per_turn'


class DealDirection(Enum):
    INBOUND = 'Inbound'
    OUTBOUND = 'Outbound'
    EXCHANGE = 'Exchange'


@dataclass(frozen=True)
class RecurringDeal:
    deal_type: DealType
    kind: DealKind
    direction: DealDirection
    gold: int = 0
    resource: str = ''
    duration: int = 20
    start: int = 0
    against: int | None = None

    def __post_init__(self) -> None:
        if self.gold < 0 or self.duration < 0 or self.start < 0:
            raise ValueError('Deal gold, duration and start must be nonnegative')
        if self.against is not None and self.against <= 0:
            raise ValueError('Deal target must be a nonbarbarian civilization')
        if self.kind == DealKind.ACCESS_GRANT and self.direction == DealDirection.EXCHANGE:
            raise ValueError('Access grants are directional')
        if self.kind == DealKind.GOLD_PER_TURN and self.direction == DealDirection.EXCHANGE:
            raise ValueError('Gold payments require a direction')
        if self.kind in (DealKind.RESOURCE_PER_TURN, DealKind.LUXURY_PER_TURN):
            if not self.resource or self.direction == DealDirection.EXCHANGE:
                raise ValueError('Resource payments require a resource and direction')

    @property
    def end(self) -> int:
        return 0 if self.kind == DealKind.PEACE and self.start == 0 else self.start + self.duration

    def turns_remaining(self, turn: int) -> int:
        return max(0, self.end - turn)

    def counterpart(self) -> 'RecurringDeal':
        opposite = {DealDirection.INBOUND: DealDirection.OUTBOUND,
                    DealDirection.OUTBOUND: DealDirection.INBOUND,
                    DealDirection.EXCHANGE: DealDirection.EXCHANGE}
        # Preserve start, unlike the legacy registration typo using gold here.
        return replace(self, direction=opposite[self.direction])

    def expires(self, turn: int, *, at_war: bool = False, locked_peace: bool = False) -> bool:
        """Legacy expiry policy; war cancellation is a separate state transition."""
        return (not at_war and not locked_peace
                and self.kind not in (DealKind.PEACE, DealKind.MUTUAL_PROTECTION)
                and self.turns_remaining(turn) == 0)

    def is_active(self, turn: int, *, locked_peace: bool = False) -> bool:
        return self.start <= turn and not self.expires(turn, locked_peace=locked_peace)


@dataclass(frozen=True)
class DiplomaticPayments:
    incoming: int
    outgoing: int

    @property
    def net(self) -> int:
        return self.incoming - self.outgoing


def payments(deals: Iterable[RecurringDeal]) -> DiplomaticPayments:
    """Sum stored agreements; expiry/removal belongs to turn processing."""
    incoming = 0
    outgoing = 0
    for deal in deals:
        if deal.kind == DealKind.GOLD_PER_TURN:
            if deal.direction == DealDirection.INBOUND:
                incoming += deal.gold
            elif deal.direction == DealDirection.OUTBOUND:
                outgoing += deal.gold
    return DiplomaticPayments(incoming, outgoing)
