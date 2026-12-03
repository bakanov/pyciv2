"""Per-turn treasury settlement and the legacy insolvency response."""
from dataclasses import dataclass
from random import Random

from .game_state import GameState
from .hydrology import Hydrology
from .player_economy import player_commerce, requires_unit_support, unit_support
from .players import Player
from .unit_lifecycle import remove_unit_state


@dataclass(frozen=True)
class TreasuryUpdate:
    net_gold: int
    science_income: int
    removed_units: tuple[int, ...] = ()
    science_cuts: int = 0
    luxury_cuts: int = 0


def settle_treasury(game: GameState, player: Player, *, rng: Random,
                    hydro: Hydrology | None = None) -> TreasuryUpdate:
    _, _, update = settle_treasury_state(game, player, rng=rng, hydro=hydro)
    return update


def settle_treasury_state(game: GameState, player: Player, *, rng: Random,
                          hydro: Hydrology | None = None) -> tuple[GameState, Player, TreasuryUpdate]:
    """Settle before production; preserve pre-cut science for the research phase.

    Remove excess supported units first, then shift science and luxury spending
    to taxes. As in the legacy engine, unaffordable maintenance after all these
    steps is an error; building liquidation is not implemented.
    """
    if player.barbarian:
        return game, player, TreasuryUpdate(0, 0)
    initial = player_commerce(game, player, hydro=hydro)
    commerce = initial
    removed: list[int] = []
    science_cuts = 0
    luxury_cuts = 0
    while player.gold + commerce.net_gold < 0:
        if commerce.unit_support > 0:
            # A removal may also take its cargo out of the support count.
            while unit_support(game, player).cost > 0:
                candidates = [unit for unit in game.units if unit.owner == player.civilization
                              and requires_unit_support(game, unit)]
                if not candidates:
                    raise ValueError('Treasury owes upkeep with no supported units to disband')
                game, result = remove_unit_state(game, candidates[rng.randrange(len(candidates))])
                updated_player = game.players[player.civilization]
                player.defeated = updated_player.defeated
                player.contacts = updated_player.contacts
                removed.extend(result.removed)
        elif player.science_rate > 0:
            player.science_rate -= 1
            player.tax_rate += 1
            science_cuts += 1
        elif player.luxury_rate > 0:
            player.luxury_rate -= 1
            player.tax_rate += 1
            luxury_cuts += 1
        else:
            raise ValueError('Treasury remains insolvent after support and spending cuts')
        # City commerce looks up its owner's rates in the current game state.
        game.players[player.civilization] = player
        commerce = player_commerce(game, player, hydro=hydro)
    player.last_gold_per_turn = commerce.net_gold
    player.gold += commerce.net_gold
    return game, player, TreasuryUpdate(commerce.net_gold, initial.beakers, tuple(removed), science_cuts, luxury_cuts)
