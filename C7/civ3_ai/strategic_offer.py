"""A scored diplomatic decision shared by the strategic policies."""
from dataclasses import dataclass

from openciv3.extended_deals import ExtendedDeal
from openciv3.trading import TradeDeal


@dataclass(frozen=True)
class StrategicOffer:
    score: float
    war: int | None = None
    treaty: ExtendedDeal | None = None
    embargo: TradeDeal | None = None

    @property
    def partner(self) -> int:
        if self.treaty is not None:
            return self.treaty.recipient
        if self.embargo is not None:
            return self.embargo.recipient
        assert self.war is not None
        return self.war

    @property
    def target(self) -> int | None:
        if self.treaty is not None:
            return self.treaty.opponent
        return None if self.embargo is None else self.embargo.embargo_target

    @property
    def kind(self) -> str:
        if self.treaty is not None:
            return self.treaty.kind
        return 'embargo' if self.embargo is not None else 'war'

    @property
    def key(self) -> tuple[str, int, int | None] | tuple[str, int, int | None, int, int, int]:
        if self.treaty is not None:
            return self.kind, self.partner, self.target, self.treaty.gold, self.treaty.city, self.treaty.repayment
        return self.kind, self.partner, self.target
