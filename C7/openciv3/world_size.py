"""World-size rules used by research, corruption, and palace costs."""
from dataclasses import dataclass
from .binary import Record


@dataclass(frozen=True)
class WorldSize:
    optimal_cities: int
    tech_rate: int
    name: str
    height: int
    civilization_distance: int
    civilization_count: int
    width: int

    @classmethod
    def from_record(cls, record: Record) -> 'WorldSize':
        return cls(record.integer(4), record.integer(8), record.text(36, 32),
                   record.integer(68), record.integer(72), record.integer(76), record.integer(80))
