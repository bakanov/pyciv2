"""Basic economic values shared by civilization-style strategy games."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Yield:
    """Food, production, and commerce produced by a tile or resource."""

    food: int
    shields: int
    commerce: int
