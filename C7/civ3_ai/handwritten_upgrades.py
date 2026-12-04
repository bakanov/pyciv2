"""Candidate code revisions for matched league trials."""


def upgrade_score(name: str, role: str, prior: float,
                  features: tuple[float, float, float]) -> float | None:
    first, second, third = features
    if name == "border_guardian" and role.startswith("defense"):
        # A current threat makes a reliable defense partner more useful.
        if second < -0.15:
            return -1
        return 0.30 * min(2, first) + 0.65 * second + third - 0.08
    if name == "siege_commander" and role.startswith("peace"):
        # End a costly war when feasible terms protect most of the gains.
        return (prior - 50) / 32 + 0.55 * first + 0.75 * second + 0.35 * third - 0.10
    if name == "treasury_keeper" and role == "loan_proposal":
        if first < 0.30:
            return -1
        return first - 1.50 * second - 0.35
    if name == "peace_broker" and role.startswith("peace"):
        return (prior - 50) / 32 + 0.75 * first + 0.75 * second + 0.45 * third + 0.20
    return None
