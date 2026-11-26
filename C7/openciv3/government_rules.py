"""Government rules and their variable-length bribery/resistance matrix."""
from dataclasses import dataclass

from .binary import Record


@dataclass(frozen=True)
class GovernmentRelation:
    can_bribe: bool
    bribery_modifier: int
    resistance_modifier: int


@dataclass(frozen=True)
class Government:
    name: str
    civilopedia_entry: str
    default_type: bool
    transition_type: bool
    requires_maintenance: bool
    toggle_1: int
    tile_penalty: bool
    trade_bonus: bool
    ruler_titles: tuple[tuple[str, str], ...]
    corruption: int
    immune_to: int
    diplomats_are: int
    spies_are: int
    relations: tuple[GovernmentRelation, ...]
    hurrying: int
    assimilation_chance: int
    draft_limit: int
    military_police_limit: int
    ruler_title_pairs_used: int
    prerequisite: int
    science_rate_cap: int
    worker_rate: int
    toggle_2: int
    toggle_3: int
    free_units: int
    free_units_per_town: int
    free_units_per_city: int
    free_units_per_metropolis: int
    unit_cost: int
    war_weariness: int
    xenophobic: bool
    force_resettle: bool

    @classmethod
    def from_record(cls, record: Record) -> "Government":
        count = record.count(396, 12)
        tail = 400 + count * 12
        return cls(
            name=record.text(28, 64), civilopedia_entry=record.text(92, 32),
            default_type=bool(record.integer(4)), transition_type=bool(record.integer(8)),
            requires_maintenance=bool(record.integer(12)), toggle_1=record.integer(16),
            tile_penalty=bool(record.integer(20)), trade_bonus=bool(record.integer(24)),
            ruler_titles=tuple((record.text(124 + i * 64, 32), record.text(156 + i * 64, 32)) for i in range(4)),
            corruption=record.integer(380), immune_to=record.integer(384),
            diplomats_are=record.integer(388), spies_are=record.integer(392),
            relations=tuple(GovernmentRelation(bool(record.integer(400 + i * 12)),
                            record.integer(404 + i * 12), record.integer(408 + i * 12)) for i in range(count)),
            hurrying=record.integer(tail), assimilation_chance=record.integer(tail + 4),
            draft_limit=record.integer(tail + 8), military_police_limit=record.integer(tail + 12),
            ruler_title_pairs_used=record.integer(tail + 16), prerequisite=record.integer(tail + 20),
            science_rate_cap=record.integer(tail + 24), worker_rate=record.integer(tail + 28),
            toggle_2=record.integer(tail + 32), toggle_3=record.integer(tail + 36),
            free_units=record.integer(tail + 44), free_units_per_town=record.integer(tail + 48),
            free_units_per_city=record.integer(tail + 52), free_units_per_metropolis=record.integer(tail + 56),
            unit_cost=record.integer(tail + 60), war_weariness=record.integer(tail + 64),
            xenophobic=bool(record.integer(tail + 68)), force_resettle=bool(record.integer(tail + 72)))
