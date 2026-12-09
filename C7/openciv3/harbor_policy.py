"""Trade preferences shared by the handwritten AI and the fitted Harbor Exchange model."""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import cache
import json
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .game_state import GameState


BOUNDS = {'reserve': (45, 180), 'growth': (45, 190), 'industry': (45, 190),
          'credit': (45, 175), 'investment': (50, 190), 'markup': (45, 175)}


@dataclass(frozen=True)
class HarborPolicy:
    # Percent of the handwritten valuation or liquidity target.
    reserve: int = 100
    growth: int = 100
    industry: int = 100
    credit: int = 100
    investment: int = 100
    markup: int = 100

    def __post_init__(self) -> None:
        for name, (low, high) in BOUNDS.items():
            value = getattr(self, name)
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f'Invalid trade policy {name} weight {value!r}')


HANDWRITTEN = HarborPolicy()
_MODEL_FILE = Path(__file__).resolve().parents[1] / 'civ3_ai' / 'harbor_policy_learned.json'


def project_value(benchmark: int, shields: int, rate: int, wait: int, stored: int, queued: bool, industry: int) -> int:
    if queued:
        return ((2 * benchmark + min(26, shields // 2) + min(18, stored)) * industry + 50) // 100
    advantage = benchmark // 2 + min(14, shields // 4) + min(8, rate) - wait
    return benchmark + (advantage * industry + 50) // 100


def working_balance(value: int, reserve: int) -> int:
    return (min(32, value) * reserve + 99) // 100


@cache
def learned_model(path: Path = _MODEL_FILE) -> tuple[str, HarborPolicy]:
    data = json.loads(path.read_text(encoding='utf-8'))
    if (type(data['version']) is not int or data['version'] != 1
            or not isinstance(data['model_id'], str) or not data['model_id'].strip()
            or not isinstance(data['weights'], dict) or set(data['weights']) != set(BOUNDS)):
        raise ValueError('Malformed Harbor Exchange model')
    return data['model_id'], HarborPolicy(**data['weights'])


_Overrides = tuple['GameState', Mapping[int, HarborPolicy]]
_override = ContextVar[_Overrides | None]('harbor_policy_override', default=None)


@contextmanager
def override_policy(game: 'GameState', choices: Mapping[int, HarborPolicy]) -> Iterator[None]:
    """Evaluate candidates with identical market, growth, debt, and production rules."""
    token = _override.set((game, choices))
    try:
        yield
    finally:
        _override.reset(token)


def policy_for(game: 'GameState', owner: int) -> HarborPolicy:
    trial = _override.get()
    if trial is not None and trial[0] is game and owner in trial[1]:
        return trial[1][owner]
    if (game.diplomacy.experimental and game.harbor_trade is not None
            and owner in game.harbor_learned_owners and not game.is_human_controlled(game.players[owner])):
        return learned_model()[1]
    return HANDWRITTEN
