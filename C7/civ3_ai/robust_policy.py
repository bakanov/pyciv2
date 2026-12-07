"""The Border Guardian's defensive priorities, extended for economic recovery."""
from dataclasses import dataclass
from typing import TYPE_CHECKING

from openciv3.extended_deals import ExtendedDeal
from openciv3.game_state import GameState
from openciv3.pathfinding import UnitPath, find_path
from openciv3.player_economy import loan_payment_due, player_commerce
from openciv3.unit_entry import can_defend_on_land, can_escort_settler
from openciv3.unit_rules import UnitOrder
from openciv3.units import Unit
from strategy.grid_geometry import distance

from .defender_ai import DefensePlan
from .war_strategy import WarStrategy

if TYPE_CHECKING:
    from .diplomacy_planner import Briefing


REJECT = -100.0


def home_defense_orders(game: GameState, owner: int) -> list[tuple[Unit, DefensePlan]]:
    """Keep a home guard and recall an existing escort before paying for another."""
    towns = [city for city in game.cities if city.owner == owner]
    if not towns:
        return []
    units = [unit for unit in game.units if unit.owner == owner and unit.transported_by is None]
    rules = game.scenario.rules.units
    visible = game.visibility[owner].visible
    threats = [tile for unit in game.units if unit.owner != owner and (unit.x, unit.y) in visible
               and unit.transported_by is None and rules[unit.prototype].attack > 0
               and (unit.owner == 0 or game.diplomacy.at_war(owner, unit.owner))
               and (tile := game.world.tile_at(unit.x, unit.y)) is not None]
    occupied = {(town.x, town.y) for town in towns}
    garrisons: dict[tuple[int, int], list[Unit]] = {point: [] for point in occupied}
    roaming = []
    waiting = {(unit.x, unit.y) for unit in units if rules[unit.prototype].orders & UnitOrder.BUILD_CITY
               and (unit.settler_mission is None or (unit.settler_mission.goal == 'build_city'
                                                     and unit.settler_mission.escort is None))}
    for unit in units:
        if unit.escorting is not None or not can_defend_on_land(game, unit):
            continue
        point = unit.x, unit.y
        if point in garrisons:
            garrisons[point].append(unit)
        elif can_escort_settler(game, unit):
            roaming.append(unit)
    orders = []
    recalled: set[int] = set()
    for city in sorted(towns, key=lambda town: (len(garrisons[town.x, town.y]), not town.capital, town.id)):
        point = city.x, city.y
        guards = garrisons[point]
        training = city.producing_unit is not None and bool(rules[city.producing_unit].orders & UnitOrder.BUILD_CITY)
        tile = game.world.tile_at(*point)
        if tile is None:
            continue
        threatened = any(enemy.continent == tile.continent and distance(game.world, enemy, tile) <= 3 for enemy in threats)
        assembling = training or threatened or point in waiting
        if guards and point not in waiting:
            guard = max(guards, key=lambda unit: (rules[unit.prototype].defense, unit.hit_points, -unit.id))
            orders.append((guard, DefensePlan(UnitPath(point, (), True), city.id)))
            spare = next((unit for unit in guards if unit.id != guard.id and can_escort_settler(game, unit)), None)
            if (training or threatened) and spare is not None:
                orders.append((spare, DefensePlan(UnitPath(point, (), True), city.id)))
        if guards and (not assembling or (len(guards) >= 2 and any(can_escort_settler(game, unit) for unit in guards))):
            continue
        nearby = []
        for unit in roaming:
            origin = game.world.tile_at(unit.x, unit.y)
            if unit.id not in recalled and origin is not None and origin.continent == tile.continent:
                travel = distance(game.world, origin, tile)
                if travel <= 8:
                    nearby.append((travel, unit.id, unit))
        for _, _, unit in sorted(nearby)[:3]:
            route = find_path(game, unit, tile)
            if route.reachable:
                orders.append((unit, DefensePlan(route, city.id)))
                recalled.add(unit.id)
                break
    return orders


@dataclass(frozen=True)
class RecoveryPosition:
    cash: int
    reserve: int
    operating_balance: int
    maximum_balance: int
    town_count: int
    exposed: int
    disorder: int
    wars: int

    @property
    def spendable(self) -> int:
        return max(0, self.cash - self.reserve + 6 * min(0, self.operating_balance))

    @property
    def crisis(self) -> bool:
        return self.cash + 6 * min(0, self.operating_balance) < self.reserve or self.disorder > 0

    def war_strategy(self) -> WarStrategy:
        share = 0.38 + 0.12 * bool(self.exposed) + 0.09 * (self.wars > 1)
        offense = 0.25 if self.town_count > 1 and not self.crisis and not self.exposed else 0.0
        return WarStrategy(share, offense)


def recovery_position(brief: 'Briefing') -> RecoveryPosition:
    game, owner = brief.game, brief.owner
    player = game.players[owner]
    towns = [city for city in game.cities if city.owner == owner and city.size > 0]
    positions = {(unit.x, unit.y) for unit in game.units
                 if unit.owner == owner and unit.escorting is None and can_defend_on_land(game, unit)}
    dues = loan_payment_due(game, owner)
    commerce = brief.commerce
    ceiling = player_commerce(game, player, science_rate=0)
    upkeep = commerce.unit_support + commerce.maintenance + dues
    # Keep a buffer measured in turns of actual obligations, including the
    # marginal upkeep of a defender and an escort in an opening with free units.
    government = game.scenario.rules.governments[player.government]
    unit_cost = government.unit_cost if government.free_units != -1 else 0
    reserve = max(10, 4 * upkeep + 4 * unit_cost)
    return RecoveryPosition(player.gold, reserve, commerce.net_gold - commerce.wealth - dues,
                            ceiling.net_gold - ceiling.wealth - dues, len(towns),
                            sum((city.x, city.y) not in positions for city in towns),
                            sum(city.disorder for city in towns), len(brief.wars))


def treaty_score(brief: 'Briefing', deal: ExtendedDeal, prior: float, features: tuple[float, float, float],
                 *, proposing: bool) -> float:
    """Score exact terms from the signer's position, with hard fiscal gates."""
    from .loan_terms import installment
    from .peace_terms import peace_price_unit, treaty_price_unit

    game, owner = brief.game, brief.owner
    other = deal.recipient if proposing else deal.requester
    state = brief.recovery
    price = deal.gold if proposing else -deal.gold
    standing = (game.diplomacy.standing(other) - 65) / 40
    baseline = (max(0.0, min(100.0, prior)) - 50) / 32
    scale = treaty_price_unit(brief)
    local = brief.proximity(owner, other)
    balance = brief.ratio(owner, other)
    enemy_pressure = max(0.0, 1.0 - balance)
    fear = max(brief.ratio(rival, owner) * brief.proximity(owner, rival) for rival in brief.wars) if brief.wars else 0.0

    if deal.kind == 'loan':
        if deal.gold <= 0 or deal.duration <= 0:
            return REJECT
        margin, interest, _ = features
        if proposing:
            payment = installment(deal)
            if (state.cash >= state.reserve or payment * 2 > state.maximum_balance
                    or payment > max(0, state.operating_balance) or state.town_count == 0):
                return REJECT
            relief = min(1.0, (state.reserve - state.cash) / max(1, deal.gold))
            return baseline + 0.8 * relief + 0.5 * min(1, margin) - 0.9 * interest - 0.25
        if (deal.gold > state.spendable or margin < 0.25 or standing < -0.5
                or game.diplomacy.at_war(owner, other)):
            return REJECT
        return baseline + 0.5 * min(2, margin) + 0.8 * standing + 0.6 * interest - 0.35

    if deal.kind == 'peace':
        if other not in brief.wars:
            return REJECT
        emergency = state.crisis or fear > 1.25 or state.wars > 1
        # A payment can prevent a larger loss, but the post-treaty treasury must
        # cover debt and regular maintenance without depending on Wealth.
        relief = max(state.spendable, state.cash // 3) if emergency and state.maximum_balance >= 0 else state.spendable
        if price > relief:
            return REJECT
        exhaustion, land, gold = features
        if land < 0:
            if state.town_count <= 1:
                return REJECT
            city = next((town for town in game.cities if town.id == abs(deal.city) - 1), None)
            tile = game.world.tile_at(city.x, city.y) if city is not None else None
            at_risk = tile is not None and any(attack > 0 and brief.nearby(position, [tile])
                                              for position, attack, _ in brief.land_forces.get(other, ()))
            if not emergency or not at_risk or (balance >= 1.1 and state.wars == 1) or (state.town_count == 2 and gold < 0):
                return REJECT
        price_impact = price / max(1, peace_price_unit(brief))
        return (0.50 * baseline + 0.60 * exhaustion + 1.0 * enemy_pressure + 0.35 * min(2, fear)
                + 0.28 * min(2, state.wars - 1) + 0.42 * emergency
                + 0.80 * min(1.5, max(-1.5, land)) - 0.55 * max(-2, min(2, price_impact)) + 0.10)

    if price > state.spendable:
        return REJECT
    payment = max(-1.5, min(1.5, 2 * price / max(1, scale)))
    if deal.kind == 'non_aggression':
        if standing < -0.65 and (price > 0 or enemy_pressure < 0.35):
            return REJECT
        return 0.35 * baseline + 0.4 * local + 0.6 * enemy_pressure + 0.6 * standing - payment + 0.08

    if deal.kind == 'defense':
        if standing < -0.3 or local <= 0 or state.town_count < 2 or state.maximum_balance < 0:
            return REJECT
        shared = max((min(brief.proximity(owner, rival), brief.proximity(other, rival))
                      * min(1.6, brief.ratio(rival, owner)) for rival in brief.contacts
                      if rival != other and (rival in brief.wars or game.diplomacy.at_war(other, rival))), default=0.0)
        burden = sum(game.diplomacy.at_war(other, rival) for rival in brief.contacts
                     if rival not in (other, owner) and rival not in brief.wars)
        return 0.3 * baseline + 1.05 * shared + 0.85 * standing + 0.2 * local - 0.35 * burden - payment - 0.22

    if deal.kind == 'passage':
        if local <= 0 or standing < -0.5:
            return REJECT
        if proposing:
            route = max((brief.proximity(other, rival) for rival in brief.wars), default=0.0)
            return 0.4 * baseline + 0.6 * local + 0.8 * route + 0.35 * standing - payment - 0.24
        # Foreign attackers near an exposed city make an open corridor risky.
        forces = sum(attack for tile, attack, _ in brief.land_forces.get(other, ())
                     if brief.nearby(tile, brief.centers[owner]))
        danger = min(1.0, forces / max(12, brief.power[owner])) * (1.25 if state.exposed else 0.65)
        return 0.30 * baseline + 0.50 * standing + 0.2 * local - danger - payment - 0.10

    if deal.kind in ('joint_war', 'sponsor_war'):
        enemy = deal.opponent
        # Keep the Border Guardian's refusal to open another offensive front.
        # An existing defender can recruit help against the enemy it already faces.
        if (deal.kind == 'sponsor_war' or enemy not in brief.wars or enemy is None
                or standing < -0.4 or brief.proximity(other, enemy) <= 0):
            return REJECT
        allied_strength = brief.ratio(other, enemy)
        return 0.35 * baseline + 0.72 * min(1.5, allied_strength) + 0.45 * standing - payment - 0.22

    return REJECT
