"""Reproducible score variation for strategic AI choices."""
from hashlib import blake2b
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from openciv3.game_state import GameState

DEFAULT_DECISION_NOISE = 0.125


def decision_jitter(game: "GameState", owner: int, role: str, action: tuple[int, ...],
                    strength: float, *, turn: int | None = None) -> float:
    """Draw a score offset without advancing the engine's random stream."""
    if strength == 0:
        return 0.0
    address = repr((game.seed, game.turn if turn is None else turn, owner, role, action)).encode("ascii")
    bits = int.from_bytes(blake2b(address, digest_size=8).digest(), "little")
    uniform = (bits >> 11) / (1 << 53)
    return strength * (2 * uniform - 1)
