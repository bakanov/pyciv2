"""Per-turn treasury settlement and the legacy insolvency response."""
from dataclasses import dataclass, replace
from random import Random

from .building_rules import BuildingEffect
from .city_economy import city_maintenance, pays_trade_maintenance
from .cities import City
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
    removed_buildings: tuple[tuple[int, int], ...] = ()

    @property
    def emergency_cuts(self) -> bool:
        return (bool(self.removed_units) or self.science_cuts > 0 or self.luxury_cuts > 0
                or bool(self.removed_buildings))


def _forfeit_improvement(game: GameState, owner: int) -> tuple[int, int] | None:
    catalog = game.scenario.rules.buildings
    protected = BuildingEffect.CENTER_OF_EMPIRE | BuildingEffect.WONDER | BuildingEffect.SMALL_WONDER
    trade_paid = pays_trade_maintenance(game, owner)
    chosen: tuple[int, int, City] | None = None
    rank: tuple[int, int, int, int] | None = None
    for index, city in enumerate(game.cities):
        if city.owner != owner:
            continue
        upkeep = city_maintenance(game, city, trade_maintenance_paid=trade_paid)
        for item_index, item in enumerate(city.buildings):
            building = catalog[item.building]
            if building.maintenance_cost <= 0 or building.effects & protected:
                continue
            reduced = replace(city, buildings=city.buildings[:item_index] + city.buildings[item_index + 1:])
            saving = upkeep - city_maintenance(game, reduced, trade_maintenance_paid=trade_paid)
            priority = (building.cost, -saving, city.id, item_index)
            if saving > 0 and (rank is None or priority < rank):
                chosen, rank = (index, item_index, reduced), priority
    if chosen is None:
        return None
    index, item_index, reduced = chosen
    item = game.cities[index].buildings[item_index]
    game.cities[index] = reduced
    return reduced.id, item.building


def settle_treasury(game: GameState, player: Player, *, rng: Random,
                    hydro: Hydrology | None = None) -> TreasuryUpdate:
    _, _, update = settle_treasury_state(game, player, rng=rng, hydro=hydro)
    return update


def settle_treasury_state(game: GameState, player: Player, *, rng: Random,
                          hydro: Hydrology | None = None) -> tuple[GameState, Player, TreasuryUpdate]:
    """Settle before production; preserve pre-cut science for the research phase.

    Remove excess supported units first, then shift science and luxury spending
    to taxes. Experimental campaigns can then forfeit an ordinary improvement
    whose upkeep they cannot pay.
    """
    if player.barbarian:
        return game, player, TreasuryUpdate(0, 0)
    initial = player_commerce(game, player, hydro=hydro)
    commerce = initial
    removed: list[int] = []
    removed_buildings: list[tuple[int, int]] = []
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
        elif game.diplomacy.experimental and commerce.maintenance > 0:
            loss = _forfeit_improvement(game, player.civilization)
            if loss is None:
                raise ValueError('Treasury remains insolvent after support and spending cuts')
            removed_buildings.append(loss)
        else:
            raise ValueError('Treasury remains insolvent after support and spending cuts')
        # City commerce looks up its owner's rates in the current game state.
        game.players[player.civilization] = player
        commerce = player_commerce(game, player, hydro=hydro)
    player.last_gold_per_turn = commerce.net_gold
    player.gold += commerce.net_gold
    return game, player, TreasuryUpdate(commerce.net_gold, initial.beakers, tuple(removed), science_cuts, luxury_cuts,
                                       tuple(removed_buildings))
