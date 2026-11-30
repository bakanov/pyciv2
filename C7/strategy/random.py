"""Deterministic subtractive random sequence for reproducible generation.

The implementation is independent of Python's ambient random state, allowing
callers to preserve seeded behavior across runs and separate random streams.
"""
from dataclasses import dataclass, field

_MAX = 2147483647


def seed32(value: int) -> int:
    return (value + 2**31) % 2**32 - 2**31


@dataclass
class MapRandom:
    seed: int
    _values: list[int] = field(default_factory=list)
    _index: int = 0
    _other: int = 21

    def __post_init__(self) -> None:
        seed = seed32(self.seed)
        previous = 161803398 - (_MAX if seed == -2147483648 else abs(seed))
        self._values = [0] * 56
        self._values[55] = previous
        current = 1
        for index in range(1, 55):
            slot = 21 * index % 55
            self._values[slot] = current
            current = seed32(previous - current)
            if current < 0:
                current += _MAX
            previous = self._values[slot]
        for _ in range(4):
            for index in range(1, 56):
                self._values[index] = seed32(self._values[index] - self._values[1 + (index + 30) % 55])
                if self._values[index] < 0:
                    self._values[index] += _MAX
        self._index = 0
        self._other = 21

    def _sample(self) -> int:
        self._index = self._index + 1 if self._index < 55 else 1
        self._other = self._other + 1 if self._other < 55 else 1
        value = seed32(self._values[self._index] - self._values[self._other])
        if value == _MAX:
            value -= 1
        if value < 0:
            value += _MAX
        self._values[self._index] = value
        return value

    def next_double(self) -> float:
        return self._sample() * (1.0 / _MAX)

    def next(self, maximum: int | None = None) -> int:
        if maximum is None:
            return self._sample()
        if not 0 <= maximum <= _MAX:
            raise ValueError('Random upper bound must be a nonnegative Int32')
        return int(self.next_double() * maximum)

    def next_range(self, minimum: int, maximum: int) -> int:
        if not -2147483648 <= minimum <= maximum <= _MAX:
            raise ValueError('Invalid Int32 random range')
        span = maximum - minimum
        if span <= _MAX:
            return int(self.next_double() * span) + minimum
        value = self._sample()
        if self._sample() % 2 == 0:
            value = -value
        sample = (float(value) + (_MAX - 1)) / (2 * _MAX - 1)
        return int(sample * span) + minimum

    def shuffle[T](self, values: list[T]) -> None:
        """Forward Fisher–Yates, matching seeded System.Random.Shuffle."""
        for index in range(len(values) - 1):
            other = self.next_range(index, len(values))
            values[index], values[other] = values[other], values[index]


def shuffled_indices(random: MapRandom, values: list[int]) -> list[int]:
    for index in range(len(values) - 1):
        other = random.next_range(index, len(values))
        values[index], values[other] = values[other], values[index]
    return values


def shuffled_points(random: MapRandom, values: list[tuple[int, int]]) -> list[tuple[int, int]]:
    for index in range(len(values) - 1):
        other = random.next_range(index, len(values))
        values[index], values[other] = values[other], values[index]
    return values
