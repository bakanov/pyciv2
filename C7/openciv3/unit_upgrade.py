"""Apply civilization-specific unit upgrades at a suitable city."""
from dataclasses import dataclass

from .building_effects import effective_buildings
from .building_rules import BuildingEffect
from .game_state import GameState
from .production_eligibility import can_train, unit_upgrade_candidates
from .trade_network import TradeNetwork
from .unit_rules import UnitDomain, UnitOrder
from .units import Unit


_UPGRADE_FACILITY = {
    UnitDomain.LAND: BuildingEffect.VETERAN_GROUND_UNITS,
    UnitDomain.SEA: BuildingEffect.VETERAN_SEA_UNITS,
    UnitDomain.AIR: BuildingEffect.VETERAN_AIR_UNITS,
}


@dataclass(frozen=True)
class UpgradeQuote:
    prototype: int
    gold: int


def upgrade_quote(game: GameState, unit: Unit) -> UpgradeQuote | None:
    rules = game.scenario.rules
    source = rules.units[unit.prototype]
    allows_upgrade = bool(source.orders & UnitOrder.UPGRADE_UNIT or source.upgrade_branches)
    if (not allows_upgrade or unit.movement_remaining <= 0
            or unit.transported_by is not None or any(member.transported_by == unit.id for member in game.units)):
        return None
    city = next((city for city in game.cities
                 if city.owner == unit.owner and (city.x, city.y) == (unit.x, unit.y)), None)
    facility = _UPGRADE_FACILITY.get(source.domain)
    if city is None or facility is None:
        return None
    player = game.players[unit.owner]
    local = effective_buildings(city, game.cities, game.players, game.world, rules)
    if not any(rules.buildings[item.building].effects & facility
               and rules.buildings[item.building].rendered_obsolete_by not in player.known_technologies
               for item in local):
        return None
    network = TradeNetwork(game, owner=unit.owner)
    available = [index for index in unit_upgrade_candidates(game, unit.owner, unit.prototype)
                 if rules.units[index].domain == source.domain
                 and can_train(game, city, index, allow_lesser_units=True, network=network)]
    if not available:
        return None
    # Scenario prices need not increase through an upgrade chain. A trainable
    # successor takes precedence over its predecessors, even across a skipped rank.
    links = rules.unit_upgrade_links
    predecessors: set[int] = set()
    for candidate in available:
        visited = {candidate}
        pending: list[int] = list(links[candidate])
        while pending:
            successor = pending.pop()
            if successor in visited:
                continue
            visited.add(successor)
            if unit.owner in rules.units[successor].available_to:
                pending.extend(list(links[successor]))
        if any(other != candidate and other in visited for other in available):
            predecessors.add(candidate)
    target = max((index for index in available if index not in predecessors),
                 key=lambda index: (rules.units[index].shield_cost, -index), default=None)
    if target is None:
        raise ValueError('Cyclic unit upgrade candidates')
    cost = max(0, (rules.units[target].shield_cost - source.shield_cost) * rules.global_rules[0].upgrade_cost)
    if any(rules.buildings[item.building].effects & BuildingEffect.CHEAPER_UPGRADES
           and rules.buildings[item.building].rendered_obsolete_by not in player.known_technologies
           for owned in game.cities if owned.owner == unit.owner for item in owned.buildings):
        cost //= 2
    return UpgradeQuote(target, cost)
