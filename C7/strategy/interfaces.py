"""Small contracts for turn sequencing and deterministic decision-making."""
from typing import Protocol, TypeVar


Event = TypeVar("Event", covariant=True)


class EventSource(Protocol[Event]):
    """A resumable source of presentation-neutral turn events."""

    def advance(self) -> Event:
        """Advance one bounded phase and return its observable event."""
        ...


class RandomSource(Protocol):
    """Random operations accepted by reproducible gameplay decisions."""

    def random(self) -> float: ...

    def randrange(self, stop: int) -> int: ...
