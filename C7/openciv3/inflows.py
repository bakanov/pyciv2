"""Typed replacements for the built-in Lua production inflows."""
from enum import Enum


class Inflow(Enum):
    WEALTH = 'Wealth'


    @classmethod
    def from_legacy_name(cls, name: str) -> "Inflow":
        if name.casefold() in ('wealth', 'благосостояние'):
            return cls.WEALTH
        raise ValueError(f'Unsupported production inflow: {name!r}')


class WealthRule(Enum):
    UNAVAILABLE = 'unavailable'
    NO_YIELD = 'no_yield'
    COMMERCE = 'inflows.result.wealth.commerce'


def wealth_commerce(useful_shields: int, shields_per_gold: int, doubled: bool) -> int:
    if useful_shields < 0 or shields_per_gold <= 0:
        raise ValueError('Wealth requires nonnegative shields and a positive conversion ratio')
    # MoonSharp DoubleToType uses Convert.ToInt32: nearest, ties to even.
    # Retain the Lua rule's minimum even when disorder/anarchy removes shields.
    return round(max(1.0, useful_shields * (2 if doubled else 1) / shields_per_gold))
