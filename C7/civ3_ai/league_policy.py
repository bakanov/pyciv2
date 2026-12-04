"""Portable inference for the league's 52-weight artifacts."""
from dataclasses import dataclass
import json
from math import isfinite
from pathlib import Path

from .war_strategy import WarStrategy

ROLES = (
    "war", "joint_war_proposal", "joint_war_response", "loan_proposal", "loan_response",
    "non_aggression_proposal", "non_aggression_response", "defense_proposal", "defense_response",
    "passage_proposal", "passage_response", "peace_proposal", "peace_response",
)


@dataclass(frozen=True)
class LeaguePolicy:
    id: int
    weights: tuple[float, ...]
    war_strategy: WarStrategy | None = None

    def __post_init__(self) -> None:
        if (type(self.id) is not int or not 0 <= self.id < 2**64 or len(self.weights) != 4 * len(ROLES)
                or any(type(w) not in (int, float) or not isfinite(w) or abs(w) > 8 for w in self.weights)):
            raise ValueError("A policy requires an unsigned ID and 52 finite weights in [-8, 8]")

    @classmethod
    def from_record(cls, row: dict) -> "LeaguePolicy":
        strategy = row.get("war_strategy")
        if strategy is not None:
            if not isinstance(strategy, dict) or set(strategy) != {"military_share", "offensive_bias"}:
                raise ValueError("War strategy needs a military share and an offensive bias")
            strategy = WarStrategy(strategy["military_share"], strategy["offensive_bias"])
        return cls(row["id"], tuple(row["weights"]), strategy)

    def terms(self, role: str, features: tuple[float, float, float]) -> tuple[float, ...]:
        start = 4 * ROLES.index(role)
        inputs = (1.0, *(max(-3.0, min(3.0, feature)) for feature in features))
        return tuple(value * weight for value, weight in zip(
            inputs, self.weights[start:start + 4], strict=True))

    def score(self, role: str, prior: float, features: tuple[float, float, float]) -> float:
        # Rust sums the four weighted terms first, then adds the shared prior.
        return (max(0.0, min(100.0, prior)) - 50.0) / 32.0 + sum(self.terms(role, features), 0.0)


def load_policies(path: Path, ids: set[int] | None = None) -> dict[int, LeaguePolicy]:
    policies: dict[int, LeaguePolicy] = {}
    with path.open(encoding="utf-8") as source:
        for line in source:
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict) or type(row.get("id")) is not int:
                raise ValueError("Invalid league policy record")
            policy_id = row["id"]
            if ids is not None and policy_id not in ids:
                continue
            if policy_id in policies or not isinstance(row.get("weights"), list):
                raise ValueError(f"Invalid or duplicate league policy {policy_id}")
            policies[policy_id] = LeaguePolicy.from_record(row)
    if ids is not None and ids - policies.keys():
        raise ValueError(f"Missing policy IDs: {sorted(ids - policies.keys())}")
    return policies
