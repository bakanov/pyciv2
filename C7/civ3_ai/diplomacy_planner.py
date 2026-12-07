"""STRIPS planning for strategic diplomacy."""
from collections import deque
from dataclasses import dataclass, field, replace
from functools import cached_property
from random import Random

from openciv3.diplomacy_actions import WarDeclaration, accepts_contact, declare_war
from openciv3.extended_deals import ExtendedDeal, can_grant_access, execute_extended_deal, validate_extended_deal
from openciv3.game_state import GameState
from openciv3.player_economy import PlayerCommerce, loan_payment_due, player_commerce
from openciv3.players import Player
from openciv3.recurring_deals import DealKind
from openciv3.rules import TechnologyEffect
from openciv3.trading import (
    TradeDeal, TradeOffer, can_offer_right_of_passage, embargo_targets,
    execute_deal_state, proposal_values,
)
from openciv3.unit_rules import UnitDomain
from openciv3.world import Tile
from strategy.grid_geometry import distance

from .civilization_ai import CivilizationAI
from .decision_noise import DEFAULT_DECISION_NOISE, decision_jitter
from .strategic_ai import StrategyUpdate, reevaluate_priorities_state
from .robust_policy import RecoveryPosition, recovery_position

WAR = 'declare-war'
PEACE = 'offer-peace'
PASSAGE = 'offer-passage'
EMBARGO = 'offer-embargo'
ALLIANCE = 'offer-alliance'
FRONT_RANGE = 8
TREASURY_RESERVE = 20
CAMPAIGN_TURNS = 6
EXTRA_WAR_COST = 3


@dataclass(frozen=True)
class Goal:
    kind: str
    partner: int
    score: float
    enemy: int | None = None


@dataclass(frozen=True)
class Operator:
    name: str
    requires: set[str]
    adds: set[str]
    removes: set[str]


@dataclass(frozen=True)
class Decision:
    turn: int
    owner: int
    goal: Goal | None
    plan: tuple[str, ...]
    result: str


def describe_decision(game: GameState, decision: Decision) -> str:
    civilizations = game.scenario.civilizations
    prefix = f"Diplomacy turn {decision.turn}, {civilizations[decision.owner].name}"
    goal = decision.goal
    if goal is None:
        return f"{prefix}: {decision.result}"
    partner = civilizations[goal.partner].name
    enemy = f" against {civilizations[goal.enemy].name}" if goal.enemy is not None else ""
    sequence = "; " + " → ".join(decision.plan) if decision.plan else ""
    return f"{prefix}: {goal.kind} with {partner}{enemy} [{goal.score:.1f}{sequence}] → {decision.result}"


@dataclass
class Briefing:
    """Military estimates use the civilization's map knowledge."""
    game: GameState
    owner: int
    contacts: tuple[int, ...] = field(init=False)
    wars: tuple[int, ...] = field(init=False)
    power: dict[int, float] = field(init=False)
    centers: dict[int, list[Tile]] = field(init=False)
    land_forces: dict[int, list[tuple[Tile, int, int]]] = field(init=False)
    visible_centers: dict[int, list[Tile]] = field(init=False)

    def __post_init__(self) -> None:
        game = self.game
        self.contacts = tuple(sorted(other for other in game.players[self.owner].contacts
                                     if other > 0 and game.players[other].included and not game.players[other].defeated))
        self.wars = tuple(other for other in self.contacts if game.diplomacy.at_war(self.owner, other))
        knowledge = game.visibility[self.owner]
        faction = (self.owner, *self.contacts)
        self.centers = {owner: [] for owner in faction}
        self.visible_centers = {owner: [] for owner in faction}
        for city in game.cities:
            point = city.x, city.y
            if (city.owner in self.centers and city.size > 0
                    and (city.owner == self.owner or point in knowledge.known)
                    and (tile := game.world.tile_at(*point)) is not None):
                self.centers[city.owner].append(tile)
                if city.owner == self.owner or point in knowledge.visible:
                    self.visible_centers[city.owner].append(tile)
        self.power = {owner: 12.0 + 5.0 * len(self.centers[owner]) for owner in faction}
        self.land_forces = {owner: [] for owner in faction}
        for unit in game.units:
            if unit.owner in self.power and (unit.owner == self.owner or (unit.x, unit.y) in knowledge.visible):
                kind = game.scenario.rules.units[unit.prototype]
                self.power[unit.owner] += (kind.attack + kind.defense) * max(0, unit.hit_points)
                if (kind.domain == UnitDomain.LAND and unit.transported_by is None and unit.hit_points > 0
                        and (kind.attack > 0 or kind.defense > 0)
                        and (tile := game.world.tile_at(unit.x, unit.y)) is not None):
                    self.land_forces[unit.owner].append(
                        (tile, kind.attack * unit.hit_points, max(kind.attack, kind.defense) * unit.hit_points))
        # A town with no visible garrison can still raise troops. Use a
        # minimum estimate based on known cities for each rival's army.
        for opponent in self.contacts:
            self.power[opponent] = max(self.power[opponent], 12 + 24 * len(self.centers[opponent]))

    def ratio(self, owner: int, opponent: int) -> float:
        return min(3.0, self.power.get(owner, 12) / self.power.get(opponent, 12))

    def proximity(self, first: int, second: int) -> float:
        separation = min((distance(self.game.world, a, b)
                          for a in self.centers.get(first, ()) for b in self.centers.get(second, ())
                          if a.continent == b.continent), default=30)
        return max(0, 1 - separation / 18)

    @cached_property
    def commerce(self) -> PlayerCommerce:
        return player_commerce(self.game, self.game.players[self.owner])

    @property
    def net_gold(self) -> int:
        return self.commerce.net_gold - loan_payment_due(self.game, self.owner)

    @cached_property
    def recovery(self) -> RecoveryPosition:
        return recovery_position(self)

    def nearby(self, tile: Tile, centers: list[Tile]) -> bool:
        return any(tile.continent == city.continent
                   and distance(self.game.world, tile, city) <= FRONT_RANGE for city in centers)

    def offensive_position(self, enemy: int) -> tuple[float, str]:
        game, owner = self.game, self.owner
        diplomacy = game.diplomacy
        if diplomacy.locked_peace(owner, enemy):
            return 0, 'locked alliance'
        for pair in ((owner, enemy), (enemy, owner)):
            relation = diplomacy.relationships.get(pair)
            if relation is None:
                continue
            if relation.mutual_protection:
                return 0, 'defensive commitment to target'
            if any(deal.kind == DealKind.PEACE and deal.duration > 0
                   and deal.start <= game.turn < deal.start + deal.duration for deal in relation.deals):
                return 0, 'recent peace is still in force'

        own_cities = self.centers[owner]
        targets = self.visible_centers[enemy]
        if len(own_cities) < 2:
            return 0, 'fewer than two cities'
        if not any(self.nearby(target, own_cities) for target in targets):
            return 0, 'no visible target city within land-front range'
        if self.wars:
            return 0, 'already fighting another civilization'

        ready: list[int] = []
        reserves: list[tuple[Tile, int]] = []
        for tile, attack, _ in self.land_forces[owner]:
            if attack > 0:
                if self.nearby(tile, targets):
                    ready.append(attack)
                else:
                    reserves.append((tile, attack))
        if len(ready) < 2:
            return 0, 'fewer than two local attackers'
        if (game.players[owner].gold + CAMPAIGN_TURNS * min(0, self.net_gold - EXTRA_WAR_COST)
                < TREASURY_RESERVE):
            return 0, f'treasury cannot fund a short campaign (net {self.net_gold:+d} gold/turn)'
        if sum(city.disorder for city in game.cities if city.owner == owner and city.size > 0) * 2 >= len(own_cities):
            return 0, 'too many cities in disorder'

        direct = sum(guard for tile, _, guard in self.land_forces[enemy] if self.nearby(tile, own_cities))
        # Unobserved reserves remain possible even when the visible garrison is small.
        defense = max(direct, 6 * sum(self.nearby(city, own_cities) for city in targets))
        guarantees = 0
        for ally in self.contacts:
            pact = diplomacy.relationships.get((enemy, ally))
            if (ally != enemy and pact is not None and pact.mutual_protection
                    and not diplomacy.at_war(ally, enemy) and not diplomacy.at_war(ally, owner)
                    and not diplomacy.locked_peace(ally, owner)):
                guarantees += 1
                nearby_guards = [(tile, guard) for tile, _, guard in self.land_forces[ally]
                                 if self.nearby(tile, own_cities)]
                ally_force = max(12, sum(guard for _, guard in nearby_guards))
                defense += ally_force
                front = [tile for tile, _ in nearby_guards] or [
                    city for city in self.visible_centers[ally] if self.nearby(city, own_cities)]
                if front:
                    # An army assigned to the primary attack cannot cover this front too.
                    reserve = sum(attack for tile, attack in reserves if self.nearby(tile, front))
                    if reserve < ally_force:
                        name = game.scenario.civilizations[ally].name
                        return 0, f'{name} can open a second front (reserve {reserve}, threat {ally_force})'
        attack = sum(ready)
        ratio = attack / defense
        evidence = f'local attack {attack}, defense {defense} ({guarantees} guarantees), net {self.net_gold:+d} gold/turn'
        if ratio < 1.25:
            return 0, f'insufficient force advantage ({evidence})'
        score = (20 * (min(ratio, 3) - 1) + 22 * self.proximity(owner, enemy) - 30
                 - 15 * self.commercial_ties(owner, enemy) - 25 * (enemy in diplomacy.passage_grants(owner))
                 - 15 * guarantees)
        return score, evidence if score > 0 else f'cost outweighs the local advantage ({evidence})'

    @property
    def spendable_treasury(self) -> int:
        return max(0, self.game.players[self.owner].gold - TREASURY_RESERVE
                   + CAMPAIGN_TURNS * min(0, self.net_gold))

    def commercial_ties(self, first: int, second: int) -> int:
        relation = self.game.diplomacy.relationships.get((first, second))
        return sum(deal.is_active(self.game.turn)
                   and deal.kind in (DealKind.GOLD_PER_TURN, DealKind.RESOURCE_PER_TURN, DealKind.LUXURY_PER_TURN)
                   for deal in (relation.deals if relation is not None else ()))

    def pact_risk(self, enemy: int) -> float:
        return sum(0.7 + self.ratio(ally, self.owner) for ally in self.contacts
                   if (pact := self.game.diplomacy.relationships.get((enemy, ally))) is not None
                   and pact.mutual_protection
                   and not self.game.diplomacy.at_war(self.owner, ally)
                   and not self.game.diplomacy.locked_peace(self.owner, ally))

    def commitment(self, enemy: int) -> bool:
        return any(first == self.owner and any(
            deal.kind == DealKind.MILITARY_ALLIANCE and deal.against == enemy
            and deal.is_active(self.game.turn) for deal in relation.deals)
            for (first, _), relation in self.game.diplomacy.relationships.items())


def ranked_goals(brief: Briefing, war_checks: dict[int, tuple[float, str]] | None = None, *,
                 decision_noise: float = DEFAULT_DECISION_NOISE) -> list[Goal]:
    game, owner = brief.game, brief.owner
    diplomacy = game.diplomacy
    goals: list[Goal] = []
    for partner in brief.contacts:
        if partner in brief.wars:
            disadvantage = brief.ratio(partner, owner)
            score = 25 * (len(brief.wars) - 1) + 10 * (disadvantage - 1) - 5
            if brief.commitment(partner):
                score -= 35
            goals.append(Goal(PEACE, partner, score))
        else:
            if war_checks is not None and partner in war_checks:
                score, evidence = war_checks[partner]
            else:
                score, evidence = brief.offensive_position(partner)
            if war_checks is not None:
                war_checks[partner] = score, evidence
            goals.append(Goal(WAR, partner, score))

        for enemy in brief.wars:
            if partner == enemy or diplomacy.locked_peace(partner, enemy):
                continue
            corridor = brief.proximity(owner, partner) + brief.proximity(partner, enemy)
            advantage = brief.ratio(enemy, owner)
            goals.append(Goal(PASSAGE, partner, 30 * corridor - 20, enemy))
            goals.append(Goal(EMBARGO, partner, 8 * advantage + 8 * brief.proximity(partner, enemy)
                              - 12 * brief.commercial_ties(partner, enemy) - 9, enemy))
            if partner not in brief.wars:
                score = (16 * advantage + 13 * brief.proximity(partner, enemy)
                         + 8 * diplomacy.at_war(partner, enemy) - 21)
                goals.append(Goal(ALLIANCE, partner, score, enemy))
    eligible = []
    for goal in goals:
        if goal.score > 0:
            jitter = decision_jitter(game, owner, goal.kind, (goal.partner, goal.enemy or 0), decision_noise)
            eligible.append(replace(goal, score=goal.score + 32 * jitter))
    return sorted((goal for goal in eligible if goal.score > 0),
                  key=lambda goal: (-goal.score, goal.partner, goal.kind, goal.enemy or 0))


def solve_goal(game: GameState, owner: int, goal: Goal, *, allow_human_partner: bool = False) -> tuple[str, ...]:
    """Plan with symbolic preconditions and effects for a single partner."""
    partner, enemy = goal.partner, goal.enemy
    diplomacy = game.diplomacy
    at_war = diplomacy.at_war(owner, partner)
    facts = {'war' if at_war else 'peace'}
    operators: list[Operator] = []
    if not diplomacy.locked_peace(owner, partner):
        operators.append(Operator(WAR, {'peace'}, {'war'}, {'peace', 'passage'}))
    if ((game.is_human_controlled(game.players[partner]) and not allow_human_partner)
            or not accepts_contact(game, partner, owner)):
        operators = [operator for operator in operators if goal.kind == WAR]
    else:
        if not diplomacy.locked_war(owner, partner):
            operators.append(Operator(PEACE, {'war'}, {'peace'}, {'war'}))
        if diplomacy.has_passage(owner, partner, game.turn):
            facts.add('passage')
        if diplomacy.experimental:
            can_seek_passage = at_war or can_grant_access(game, owner, partner)
        else:
            known = game.players[owner].known_technologies | game.players[partner].known_technologies
            can_seek_passage = can_offer_right_of_passage(game, owner, partner) or (
                at_war and game.scenario.rules.deal_duration > 0 and any(
                    game.scenario.rules.technologies[index].effects & TechnologyEffect.RIGHT_OF_PASSAGE
                    for index in known))
        if can_seek_passage:
            operators.append(Operator(PASSAGE, {'peace'}, {'passage'}, set()))
        if enemy is not None and enemy in embargo_targets(game, owner, partner):
            operators.append(Operator(EMBARGO, {'peace'}, {'embargo'}, set()))
        if enemy is not None and goal.kind == ALLIANCE:
            try:
                validate_extended_deal(game, ExtendedDeal('joint_war', owner, partner, opponent=enemy))
            except ValueError:
                pass
            else:
                operators.append(Operator(ALLIANCE, {'peace'}, {'alliance'}, set()))

    desired = {WAR: 'war', PEACE: 'peace', PASSAGE: 'passage', EMBARGO: 'embargo', ALLIANCE: 'alliance'}[goal.kind]
    return next(iter(symbolic_paths(facts, operators, {desired})), ())


def symbolic_paths(facts: set[str], operators: list[Operator], desired: set[str], *,
                   alternatives: bool = False) -> list[tuple[str, ...]]:
    """Find the shortest plan, or one shortest plan per initial action."""
    initial = frozenset(facts)
    pending: deque[tuple[frozenset[str], tuple[str, ...]]] = deque([(initial, ())])
    seen = {(initial, '')}
    paths: dict[str, tuple[str, ...]] = {}
    while pending:
        state, steps = pending.popleft()
        first = steps[0] if alternatives and steps else ''
        if first in paths:
            continue
        if desired <= state:
            paths[first] = steps
            if not alternatives or not steps:
                break
            continue
        for operator in operators:
            if not operator.requires <= state:
                continue
            successor = (state - operator.removes) | operator.adds
            key = successor, (first or operator.name) if alternatives else ''
            if successor != state and key not in seen:
                seen.add(key)
                pending.append((successor, (*steps, operator.name)))
    return list(paths.values())


def preferred_plan(brief: Briefing, continuation: Goal | None, decision_noise: float,
                   war_checks: dict[int, tuple[float, str]]) -> tuple[Goal, tuple[str, ...]] | None:
    goals = ranked_goals(brief, war_checks, decision_noise=decision_noise)
    if continuation is not None and goals:
        for index, goal in enumerate(goals):
            if (goal.kind, goal.partner, goal.enemy) == (continuation.kind, continuation.partner, continuation.enemy):
                if goal.score >= goals[0].score * 0.75:
                    goals.insert(0, goals.pop(index))
                break
    for goal in goals:
        steps = solve_goal(brief.game, brief.owner, goal, allow_human_partner=True)
        if steps:
            return goal, steps
    return None


def _offer(owner: int, goal: Goal, step: str, gold: int = 0) -> TradeDeal:
    return TradeDeal(owner, goal.partner, TradeOffer(gold=gold, peace=step == PEACE),
                     TradeOffer(peace=step == PEACE), right_of_passage=step == PASSAGE,
                     embargo_target=goal.enemy if step == EMBARGO else None)


def plan_embargo(brief: Briefing, goal: Goal) -> TradeDeal | None:
    """Quote an achievable embargo selected by the STRIPS plan."""
    recipient = Briefing(brief.game, goal.partner)
    price = _required_payment(recipient, brief.owner, EMBARGO, goal.enemy)
    if price > min(20, brief.spendable_treasury, int(2 * goal.score)):
        return None
    offer = _offer(brief.owner, goal, EMBARGO, price)
    offered, requested = proposal_values(brief.game, offer)
    return offer if offered - requested >= price else None


def _required_payment(brief: Briefing, sender: int, step: str, enemy: int | None) -> int:
    if step == PEACE:
        advantage = brief.ratio(brief.owner, sender)
        return max(0, round(28 * (advantage - 1.15) - 22 * (len(brief.wars) - 1)))
    if step == PASSAGE:
        fear = brief.ratio(sender, brief.owner) - 1
        return max(0, round(8 * fear + 8 * brief.proximity(sender, brief.owner) - 5))
    assert enemy is not None
    ties = brief.commercial_ties(brief.owner, enemy)
    already_fighting = enemy in brief.wars
    if step == EMBARGO:
        return max(0, 20 * ties - 10 * already_fighting)
    if already_fighting:
        return 0
    return max(0, round(18 * brief.ratio(enemy, brief.owner) + 20 * len(brief.wars)
                        + 20 * ties + 20 * brief.pact_risk(enemy)
                        - 12 * brief.proximity(brief.owner, enemy) - 8))


def plan_diplomacy(game: GameState, owner: int, rng: Random, *,
                   continuation: Goal | None = None) -> tuple[list[Decision], WarDeclaration | None]:
    decisions: list[Decision] = []
    attempted: set[tuple[str, int, int | None]] = set()
    brief = Briefing(game, owner)
    war_checks: dict[int, tuple[float, str]] = {}
    goals = ranked_goals(brief, war_checks)
    for rival, (score, evidence) in war_checks.items():
        decisions.append(Decision(game.turn, owner, Goal(WAR, rival, score), (),
                                  f'war screen: {evidence}'))
    if continuation is not None and goals:
        for index, goal in enumerate(goals):
            if (goal.kind, goal.partner, goal.enemy) == (continuation.kind, continuation.partner, continuation.enemy):
                if goal.score >= goals[0].score * 0.75:
                    goals.insert(0, goals.pop(index))
                break
    for goal in goals:
        plan = solve_goal(game, owner, goal)
        if not plan:
            continue
        step = plan[0]
        attempt = step, goal.partner, goal.enemy if step in (EMBARGO, ALLIANCE) else None
        if attempt in attempted:
            continue
        attempted.add(attempt)
        if step == WAR:
            declaration = declare_war(game, owner, goal.partner, rng=rng)
            decisions.append(Decision(game.turn, owner, goal, plan, 'declared war'))
            return decisions, declaration
        recipient = Briefing(game, goal.partner)
        required = _required_payment(recipient, owner, step, goal.enemy)
        limit = 40 if step == PEACE else 20
        offer_limit = min(limit, brief.spendable_treasury, int(2 * goal.score))
        if step == ALLIANCE and required <= offer_limit:
            try:
                execute_extended_deal(game, ExtendedDeal('joint_war', owner, goal.partner, required,
                                                        opponent=goal.enemy), rng=rng)
            except ValueError as error:
                decisions.append(Decision(game.turn, owner, goal, plan, f'unavailable: {error}'))
                continue
            decisions.append(Decision(game.turn, owner, goal, plan, f'accepted for {required} gold'))
            return decisions, None
        if step == ALLIANCE:
            continue
        deal = _offer(owner, goal, step, min(required, offer_limit))
        try:
            offered, requested = proposal_values(game, deal)
            if offered - requested < required:
                result = f'rejected (offered {offered} gold, wanted {required})'
            else:
                execute_deal_state(game, deal)
                decisions.append(Decision(game.turn, owner, goal, plan, f'accepted for {deal.gives.gold} gold'))
                return decisions, None
        except ValueError as error:
            result = f'unavailable: {error}'
        decisions.append(Decision(game.turn, owner, goal, plan, result))
        if len(attempted) == 3:
            break
    decisions.append(Decision(game.turn, owner, None, (), 'kept current relations'))
    return decisions, None


@dataclass
class PlanningCivilizationAI(CivilizationAI):
    """Keep normal research and unit plans, replacing high-level diplomacy for selected owners."""
    owners: frozenset[int] = frozenset()
    decisions: list[Decision] = field(default_factory=list)
    remaining_goals: dict[int, Goal] = field(default_factory=dict)

    def evaluate_strategy(self, game: GameState, player: Player, *, rng: Random,
                          automated_human: bool) -> tuple[GameState, Player, StrategyUpdate | None]:
        if self.owners and player.civilization not in self.owners:
            return super().evaluate_strategy(game, player, rng=rng, automated_human=automated_human)
        owner = player.civilization
        decisions, declaration = plan_diplomacy(game, owner, rng, continuation=self.remaining_goals.pop(owner, None))
        self.decisions.extend(decisions)
        latest = decisions[-1]
        if latest.goal is not None and len(latest.plan) > 1:
            self.remaining_goals[owner] = latest.goal
        game, player, update = reevaluate_priorities_state(game, player, rng=rng, automated_human=automated_human,
                                                           opportunistic_wars=False)
        if update is not None and declaration is not None:
            update = replace(update, declaration=declaration)
        return game, player, update
