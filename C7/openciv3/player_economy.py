"""Player accounting for current cities and units.

Includes stored diplomatic payments. This module does not advance turns or
resolve a bankrupt treasury.
"""
from dataclasses import dataclass

from .building_rules import BuildingEffect
from .city_economy import city_commerce, city_maintenance, pays_trade_maintenance
from .corruption import corruption_levels
from .game_state import GameState
from .hydrology import Hydrology
from .players import Player
from .recurring_deals import payments
from .units import Unit


@dataclass(frozen=True)
class UnitSupport:
    total: int
    allowed: int
    cost: int


def requires_unit_support(game: GameState, unit: Unit) -> bool:
    return unit.nationality == unit.owner and game.scenario.rules.units[unit.prototype].require_support


def unit_support(game: GameState, player: Player) -> UnitSupport:
    rules = game.scenario.rules
    government = rules.governments[player.government]
    difficulty = game.scenario.difficulties[game.difficulty]
    sizes = rules.global_rules[0]
    units = [unit for unit in game.units if unit.owner == player.civilization]
    human = game.is_human_controlled(player)
    allowed = 0 if human else difficulty.additional_free_support
    for city in game.cities:
        if city.owner != player.civilization:
            continue
        if not human:
            allowed += difficulty.support_per_settlement
        if city.size <= sizes.maximum_level1_city_size:
            allowed += government.free_units_per_town
        elif city.size <= sizes.maximum_level2_city_size:
            allowed += government.free_units_per_city
        else:
            allowed += government.free_units_per_metropolis
    allowed += sum(not requires_unit_support(game, unit) for unit in units)
    # The legacy engine uses FreeUnits only as the all-units-free sentinel;
    # a positive value is not an additional allowance.
    if government.free_units == -1:
        allowed = len(units)
    return UnitSupport(len(units), allowed, max(0, (len(units) - allowed) * government.unit_cost))


@dataclass
class PlayerCommerce:
    corrupted: int = 0
    taxes: int = 0
    specialist_taxes: int = 0
    beakers: int = 0
    happiness: int = 0
    interest: int = 0
    maintenance: int = 0
    unit_support: int = 0
    wealth: int = 0
    from_other_civilizations: int = 0
    to_other_civilizations: int = 0
    taxable_commerce: int = 0

    @property
    def gross_gold(self) -> int:
        return self.taxes + self.specialist_taxes + self.interest + self.wealth + self.from_other_civilizations

    @property
    def net_gold(self) -> int:
        return (self.taxes + self.specialist_taxes + self.interest + self.wealth
                + self.from_other_civilizations - self.to_other_civilizations
                - self.maintenance - self.unit_support)


def loan_payment_due(game: GameState, borrower: int) -> int:
    return sum(loan.amount_due for loan in game.diplomacy.loans
               if loan.borrower == borrower and not game.players[loan.lender].defeated)


def player_commerce(game: GameState, player: Player, *, interest_rate: float | None = None,
                    max_interest: int | None = None, hydro: Hydrology | None = None,
                    science_rate: int | None = None) -> PlayerCommerce:
    """Aggregate current income and expenses."""
    result = PlayerCommerce()
    cities = [city for city in game.cities if city.owner == player.civilization]
    if not cities:
        # A civilization can survive with a settler but has no treasury flows
        # until it owns a city again. Its existing agreements remain in place.
        return result
    diplomatic = payments(deal for (owner, _), relationship in game.diplomacy.relationships.items()
                          if owner == player.civilization for deal in relationship.deals)
    result.from_other_civilizations = diplomatic.incoming
    result.to_other_civilizations = diplomatic.outgoing
    rules = game.scenario.rules
    if interest_rate is None:
        interest_rate = rules.global_rules[0].treasury_interest_rate if rules.global_rules else 0.05
    if max_interest is None:
        max_interest = rules.global_rules[0].max_interest if rules.global_rules else 50
    corruption = corruption_levels(game, owner=player.civilization)
    if hydro is None:
        hydro = Hydrology.from_world(game.world)
    interest_buildings = 0
    trade_maintenance_paid = pays_trade_maintenance(game, player.civilization)
    for city in cities:
        commerce = city_commerce(game, city, corruption[city.id], hydro, science_rate=science_rate)
        specialist_taxes = sum(rules.citizens[resident.citizen_type].taxes for resident in city.residents)
        result.corrupted += commerce.corrupted
        result.taxes += commerce.taxes - specialist_taxes
        result.specialist_taxes += specialist_taxes
        result.beakers += commerce.beakers
        result.happiness += commerce.happiness
        result.wealth += commerce.wealth
        result.taxable_commerce += commerce.taxable_commerce
        result.maintenance += city_maintenance(game, city, trade_maintenance_paid=trade_maintenance_paid)
        # Like legacy accounting, constructed interest buildings still count
        # after obsolescence; virtual wonder-granted buildings do not count.
        interest_buildings += sum(bool(rules.buildings[item.building].effects & BuildingEffect.TREASURY_EARNS_INTEREST)
                                 for item in city.buildings)
    result.unit_support = unit_support(game, player).cost
    result.interest = interest_buildings * min(int(player.gold * interest_rate), max_interest)
    return result
