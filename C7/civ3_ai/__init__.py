"""Nonhuman decision policies for the OpenCiv3 rules engine.

Exports are lazy so rules modules can import one decision module without
initializing the complete policy graph.
"""
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .civilization_ai import AIUnitTurn, CivilizationAI, UnitPlan
    from .interfaces import TurnDecisionEngine

__all__ = ["AIUnitTurn", "CivilizationAI", "TurnDecisionEngine", "UnitPlan"]


def __getattr__(name: str) -> object:
    if name in ("AIUnitTurn", "CivilizationAI", "UnitPlan"):
        from . import civilization_ai
        return getattr(civilization_ai, name)
    if name == "TurnDecisionEngine":
        from .interfaces import TurnDecisionEngine
        return TurnDecisionEngine
    raise AttributeError(name)
