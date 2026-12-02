"""Scenario time scales and display dates without Lua or engine dependencies."""
from dataclasses import dataclass
from enum import IntEnum


class TimeUnit(IntEnum):
    YEARS = 0
    MONTHS = 1
    WEEKS = 2
    DAYS = 3
    HOURS = 4


DEFAULT_TURN_LIMIT = 540
DEFAULT_SCALE: tuple[tuple[int, int], ...] = ((25, 50), (25, 40), (40, 25), (50, 20),
                                           (100, 10), (100, 5), (100, 2))
MONTHS = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')


@dataclass(frozen=True)
class CalendarDate:
    year: int
    month: int = 1
    week: int = 1
    day: int = 1
    hour: int = 12


@dataclass(frozen=True)
class Calendar:
    unit: TimeUnit = TimeUnit.YEARS
    start_year: int = -4000
    start_month: int = 1
    start_week: int = 1
    start_day: int = 1
    start_hour: int = 12
    scale: tuple[tuple[int, int], ...] = ((25, 50), (25, 40), (40, 25), (50, 20), (100, 10), (100, 5), (100, 2))
    negative_label: str = 'BC'
    positive_label: str = 'AD'

    def __post_init__(self) -> None:
        if any(turns < 0 or step < 0 for turns, step in self.scale):
            raise ValueError('Calendar scale cannot contain negative durations or increments')
        if self.unit == TimeUnit.MONTHS and not 1 <= self.start_month <= 12:
            raise ValueError('Start month must be 1–12')
        if self.unit == TimeUnit.WEEKS and not 1 <= self.start_week <= 52:
            raise ValueError('Start week must be 1–52')
        if self.unit in (TimeUnit.DAYS, TimeUnit.HOURS) and not 1 <= self.start_day <= 365:
            raise ValueError('Start day must be 1–365')
        if self.unit == TimeUnit.HOURS and not 0 <= self.start_hour < 24:
            raise ValueError('Start hour must be 0–23')

    @property
    def start(self) -> int:
        return (self.start_year, self.start_month, self.start_week, self.start_day, self.start_hour)[self.unit]

    def raw(self, turn: int) -> int:
        if turn < 0:
            raise ValueError('Turn cannot be negative')
        elapsed = self.start
        for duration, increment in self.scale:
            used = min(turn, duration)
            elapsed += used * increment
            turn -= used
            if turn == 0:
                return elapsed
        # Continue at one base unit per turn after the configured intervals.
        return elapsed + turn

    def turn_from_raw(self, value: int) -> int:
        current, turn = self.start, 0
        if value < current:
            raise ValueError('Date precedes the scenario start')
        for duration, increment in self.scale:
            if value == current:
                return turn
            end = current + duration * increment
            if increment > 0 and current < value <= end:
                steps, remainder = divmod(value - current, increment)
                if remainder:
                    raise ValueError('Date does not fall on a turn boundary')
                return turn + steps
            current, turn = end, turn + duration
        return turn + value - current

    def date(self, turn: int) -> CalendarDate:
        return self.date_from_raw(self.raw(turn))

    def date_from_raw(self, value: int) -> CalendarDate:
        """Convert a raw calendar coordinate, including dates off the turn scale."""
        if self.unit == TimeUnit.YEARS:
            return CalendarDate(value)
        if self.unit == TimeUnit.MONTHS:
            years, month = divmod(value - 1, 12)
            return CalendarDate(self.start_year + years, month=month + 1)
        if self.unit == TimeUnit.WEEKS:
            years, week = divmod(value - 1, 52)
            return CalendarDate(self.start_year + years, week=week + 1)
        if self.unit == TimeUnit.DAYS:
            years, day = divmod(value - 1, 365)
            return CalendarDate(self.start_year + years, day=day + 1)
        days, hour = divmod(value, 24)
        years, day = divmod(self.start_day - 1 + days, 365)
        return CalendarDate(self.start_year + years, day=day + 1, hour=hour)

    def display(self, turn: int) -> str:
        date = self.date(turn)
        year = f'{abs(date.year)} {self.negative_label if date.year < 0 else self.positive_label}'
        if self.unit == TimeUnit.YEARS:
            return year
        if self.unit == TimeUnit.MONTHS:
            return f'{MONTHS[date.month - 1]}, {year}'
        if self.unit == TimeUnit.WEEKS:
            return f'Week {date.week}, {year}'
        if self.unit == TimeUnit.DAYS:
            return f'Day {date.day}, {year}'
        return f'Hour {date.hour}, Day {date.day}'
