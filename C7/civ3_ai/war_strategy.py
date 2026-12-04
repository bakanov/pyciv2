"""Optional wartime production and land deployment settings."""
from dataclasses import dataclass
from math import ceil

from openciv3.game_state import GameState
from openciv3.unit_rules import UnitOrder, UnitPrototype
from openciv3.worker_rules import is_worker_prototype


@dataclass(frozen=True)
class WarStrategy:
    military_share: float
    offensive_bias: float

    def __post_init__(self) -> None:
        if any(type(value) not in (int, float) or not 0 <= value <= 1
               for value in (self.military_share, self.offensive_bias)):
            raise ValueError("Military share and offensive bias must be numbers from zero to one")

    @property
    def garrison_target(self) -> int:
        return 1 + ceil(2 * (1 - self.offensive_bias))

    @property
    def attack_range(self) -> int:
        return 2 + round(10 * self.offensive_bias)

    def with_financing(self, gold: int, net_gold: int, *, emergency_cuts: bool = False) -> "WarStrategy":
        # A deficit needs six rounds of funding beyond the cash reserve.
        runway = min(1.0, max(0, gold - 20) / (-6 * net_gold)) if net_gold < 0 else 1.0
        factor = min(runway, 0.5 if emergency_cuts else 1.0)
        return WarStrategy(self.military_share * factor, self.offensive_bias * factor)


def at_civilization_war(game: GameState, owner: int) -> bool:
    return any(player.included and not player.barbarian and not player.defeated
               and game.diplomacy.at_war(owner, player.civilization) for player in game.players)


def military_prototype(kind: UnitPrototype) -> bool:
    return (any((kind.attack, kind.defense, kind.bombard_strength))
            and not kind.orders & UnitOrder.BUILD_CITY and not is_worker_prototype(kind))
