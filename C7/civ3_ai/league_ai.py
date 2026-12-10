"""Use learned league vectors for diplomacy while OpenCiv3 runs each turn."""
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from random import Random

from openciv3.diplomacy_actions import WarDeclaration, declare_war_state
from openciv3.extended_deals import (
    ExtendedDeal, can_grant_access, current_pact, execute_extended_deal, sponsor_war_state, to_trade,
    validate_extended_deal,
)
from openciv3.game_state import GameState
from openciv3.player_economy import loan_payment_due
from openciv3.players import Player
from openciv3.recurring_deals import DealKind
from openciv3.trading import TradeDeal, validate_deal
from openciv3.trade_offer_history import OfferTerms
from openciv3.unit_entry import can_defend_on_land, can_escort_settler
from openciv3.unit_missions import plan_settler
from openciv3.unit_movement import MoveResult
from openciv3.unit_rules import UnitOrder
from openciv3.units import Unit
from openciv3.world import Tile

from .civilization_ai import AITradePause, AIUnitTurn, CivilizationAI, UnitPlan
from .campaign_planner import CampaignPlanner
from .combat_ai import CombatPlan, advance_combat_plan_state, plan_combat
from .decision_noise import DEFAULT_DECISION_NOISE, decision_jitter
from .defender_ai import defend_in_place, plan_city_defense
from .diplomacy_planner import ALLIANCE, EMBARGO, PASSAGE, PEACE, WAR, Briefing, Goal, plan_embargo, preferred_plan
from .leader_personality import LeaderPersonality, rematch_pressure, treaty_emotion
from .league_policy import ROLES, LeaguePolicy, load_policies
from .handwritten_upgrades import upgrade_score
from .loan_terms import (
    lender_quote, loan_features, loan_offers, loan_proposal_prior, loan_response_prior, price_loan_request, record_loan,
)
from .peace_terms import (
    REFERENCE_GOLD, RESERVE, peace_budget, peace_features, peace_offers, peace_response_prior,
    peace_terms_value, treaty_price_unit, war_weariness,
)
from .policy_audit import LEARNED_POLICY_START_TURN, PolicyAudit
from .production_ai import ProductionChoice
from .robust_policy import REJECT, RecoveryPosition, home_defense_orders, treaty_score as recovery_treaty_score
from .strategic_ai import StrategyUpdate, reevaluate_priorities_state
from .war_diplomacy import (
    Aggressiveness, Campaign, campaign, first_human_conflict, known_frontiers, opening_grace, territorial_contacts, war_draw,
    war_opportunity,
)
from .war_front import land_soldier, scout_front, siege_targets
from .strategic_offer import StrategicOffer
from .war_forecasting import WarForecaster
from .war_strategy import WarStrategy

def local_balance(brief: Briefing, owner: int, opponent: int) -> float:
    return (
        sum(attack for tile, attack, _ in brief.land_forces.get(owner, ())
            if brief.nearby(tile, brief.centers.get(opponent, [])))
        - sum(defense for tile, _, defense in brief.land_forces.get(opponent, ())
              if brief.nearby(tile, brief.centers.get(owner, [])))
    ) / 40.0


def standing_signal(game: GameState, other: int) -> float:
    return (game.diplomacy.standing(other) - 65) / 40.0


def terms_signal(game: GameState, brief: Briefing, deal: ExtendedDeal, proposing: bool
                 ) -> tuple[float, float, float]:
    if deal.kind == "peace":
        return peace_features(brief, deal, proposing)
    own, other = (deal.requester, deal.recipient) if proposing else (deal.recipient, deal.requester)
    unit = treaty_price_unit(brief) if deal.gold else REFERENCE_GOLD
    gold = (-deal.gold if proposing else deal.gold) / unit
    standing = standing_signal(game, other)
    wars = len(brief.wars) / 2.0
    unrest = sum(city.disorder for city in game.cities if city.owner == own)
    exhaustion = (unrest * 14 + len(brief.wars) * 6) / 65.0
    if deal.kind in ("joint_war", "sponsor_war"):
        assert deal.opponent is not None
        return local_balance(brief, other if proposing else own, deal.opponent), standing, gold
    if deal.kind == "loan":
        margin, interest = loan_features(brief, deal, proposing)
        return (margin, interest, local_balance(brief, own, other) if proposing else standing)
    if deal.kind == "non_aggression":
        return exhaustion, standing, gold
    if deal.kind == "defense":
        return wars, standing, gold
    assert deal.kind == "passage"
    route = max((brief.proximity(own, other) + brief.proximity(other, rival)
                 for rival in brief.wars), default=brief.proximity(own, other))
    return route / 2, wars if proposing else standing, gold


HANDWRITTEN = (
    "border_guardian", "coalition_builder", "expansion_planner", "honor_keeper",
    "merchant", "opportunist", "peace_broker", "risk_averse_lender",
    "siege_commander", "treasury_keeper",
)


def code_score(name: str, revised: bool, role: str, prior: float,
               features: tuple[float, float, float]) -> float:
    first, second, third = features
    if name == "border_guardian":
        if role == "war" or role.startswith("joint_war"):
            return REJECT
        if role.startswith("defense") and first == 0:
            return float(second >= (0 if revised else -0.5) and third >= 0) - 0.5
    elif name == "coalition_builder" and role.startswith("joint_war"):
        return first + second + third - (0.25 if revised else 0)
    elif name == "expansion_planner" and role == "peace_proposal":
        return first + second + third * 0.5 + (0.3 if revised else 0)
    elif name == "honor_keeper":
        if role == "war" and third > 0:
            return -1
        if role.startswith("non_aggression"):
            return second + third - (0.1 if revised else -0.2)
    elif name == "merchant" and role == "passage_response":
        return third + second * 0.2 - (0.4 if revised else 0.05)
    elif name == "opportunist" and role == "war":
        return first - (0.8 if revised else 0.4) - third
    elif name == "peace_broker":
        if role == "war":
            return -1
        if role.startswith("peace"):
            return first + second + third + (0.4 if revised else 0)
    elif name == "risk_averse_lender" and role == "loan_response":
        return first + second + third - (0.7 if revised else 0.4)
    elif name == "siege_commander" and role == "war":
        return first + second * 0.25 - third - (1.2 if revised else 0.8)
    elif name == "treasury_keeper":
        if role == "loan_proposal":
            return first - second if revised else -1
        if role.endswith("proposal") and third < 0:
            return -1
    return (prior - 50) / 32


@dataclass(frozen=True)
class RatedOffer:
    deal: ExtendedDeal
    proposal: float


@dataclass(frozen=True)
class TreatyOffer(AITradePause):
    treaty: ExtendedDeal

    def terms(self, game: GameState) -> OfferTerms:
        treaty = self.treaty
        if treaty.kind == 'peace' and not treaty.city:
            return super().terms(game)
        if treaty.kind == 'loan':
            return OfferTerms(treaty.kind, (treaty.duration,), (), (), treaty.gold, treaty.repayment)
        return OfferTerms(treaty.kind, (treaty.requester, treaty.opponent or -1, treaty.city, treaty.duration),
                          (), (), max(0, -treaty.gold), max(0, treaty.gold))


@dataclass
class LeagueCivilizationAI(CivilizationAI):
    policies: dict[int, LeaguePolicy] = field(default_factory=dict)
    handwritten: dict[int, tuple[str, bool]] = field(default_factory=dict)
    handwritten_upgrades: frozenset[str] = frozenset()
    measure: bool = False
    influence: dict[int, dict[str, list[int]]] = field(default_factory=dict)
    events: Counter[str] = field(default_factory=Counter)
    prospects: Counter[str] = field(default_factory=Counter)
    cadence: int = 4
    decision_noise: float = DEFAULT_DECISION_NOISE
    strategic_plans: dict[int, tuple[Goal, tuple[str, ...]]] = field(default_factory=dict)
    remaining_goals: dict[int, Goal] = field(default_factory=dict)
    personalities: dict[int, LeaderPersonality] = field(default_factory=dict)
    threats: dict[int, tuple[int, float]] = field(default_factory=dict)
    reported_threats: set[int] = field(default_factory=set)
    campaign_enemies: dict[int, frozenset[int]] = field(default_factory=dict)
    last_hostility_warning: int = -4
    aggressiveness: Aggressiveness = Aggressiveness.BALANCED
    campaign_planner: CampaignPlanner | None = None
    war_forecaster: WarForecaster | None = None
    policy_audit: PolicyAudit | None = None
    _recovery_positions: dict[int, RecoveryPosition] = field(default_factory=dict, init=False, repr=False)
    observed_agreements: list[tuple[TradeDeal | ExtendedDeal, str | None]] = field(default_factory=list, init=False, repr=False)
    _human_proposal: AITradePause | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        if not 0 <= self.decision_noise <= 0.5:
            raise ValueError("Diplomacy decision noise must be between zero and 0.5 score points")

    def war_strategy_for(self, game: GameState, owner: int) -> WarStrategy | None:
        if self.uses_robust_policy(game, owner):
            position = self._recovery_positions.get(owner)
            return position.war_strategy() if position is not None else WarStrategy(0.45, 0.0)
        policy = self.policies.get(owner)
        strategy = policy.war_strategy if policy is not None else None
        active = self.campaign_planner.commitments.get(owner) if self.campaign_planner is not None else None
        if active is not None and not active.failed and active.deployment is not None:
            strategy = strategy or WarStrategy(0.45, 0.45)
            if active.deployment.defensive:
                return WarStrategy(max(0.4, strategy.military_share), 0.0)
            return WarStrategy(max(0.55, strategy.military_share), max(0.65, strategy.offensive_bias))
        return strategy

    def production_commitments(self) -> dict[int, ProductionChoice]:
        if self.campaign_planner is None:
            return {}
        return {active.queue[0]: active.queue[1] for active in self.campaign_planner.commitments.values()
                if not active.failed and active.queue is not None}

    def production_results(self, completed: tuple[tuple[int, str, int], ...], cuts: tuple[int, ...]) -> None:
        if self.campaign_planner is not None:
            self.campaign_planner.completed(completed, cuts)

    def uses_robust_policy(self, game: GameState, owner: int) -> bool:
        return self.policy_audit is not None and self.policy_audit.uses_robust_policy(game, owner)

    def robust_owners(self, game: GameState) -> frozenset[int]:
        return self.policy_audit.robust_owners(game) if self.policy_audit is not None else frozenset()

    def _change_policies(self, game: GameState, owners: set[int]) -> None:
        if not owners:
            return
        for owner in owners:
            self.strategic_plans.pop(owner, None)
            self.remaining_goals.pop(owner, None)
            self._recovery_positions.pop(owner, None)
            if self.campaign_planner is not None:
                self.campaign_planner.commitments.pop(owner, None)
        for unit in game.units:
            if unit.owner in owners and isinstance(self.plans.get(unit.id), CombatPlan):
                self.plans.pop(unit.id)

    def bind_harbor_policies(self, game: GameState) -> None:
        # The economic model is usable from the first working market. Recovery
        # interventions temporarily restore the conservative handwritten profile.
        interventions = self.policy_audit.state.interventions if self.policy_audit is not None else {}
        game.harbor_learned_owners = frozenset(owner for owner in self.policies if owner not in interventions)

    def observe_round(self, game: GameState) -> None:
        if self.policy_audit is None:
            return
        if game.turn == LEARNED_POLICY_START_TURN:
            _, eligible = self.policy_audit.roster(game)
            self._change_policies(game, eligible)
        report = self.policy_audit.review(game)
        if report is None:
            self._change_policies(game, set(self.policy_audit.enforce_capacity(game)))
        else:
            self._change_policies(game, set(report.assigned) | set(report.released))

        self.bind_harbor_policies(game)

    def treasury_reserve(self, game: GameState, owner: int) -> int | None:
        active = self.campaign_planner.commitments.get(owner) if self.campaign_planner is not None else None
        plan = active.reserve if active is not None and not active.failed else None
        recovery = self._recovery_positions.get(owner) if self.uses_robust_policy(game, owner) else None
        return max(plan or 0, recovery.reserve) if recovery is not None and recovery.maximum_balance > 0 else plan

    def take_treaty_offer(self) -> AITradePause | None:
        proposal = self._human_proposal
        self._human_proposal = None
        return proposal

    def personality(self, game: GameState, owner: int) -> LeaderPersonality:
        personality = self.personalities[owner]
        # If every original aggressor has fallen, the strongest surviving
        # temperament becomes the next one to challenge the regional balance.
        if not any(profile.aggressive and not game.players[rival].defeated
                   for rival, profile in self.personalities.items()):
            heir = next((rival for rival in self.personalities if not game.players[rival].defeated), None)
            if owner == heir:
                return replace(personality, aggressive=True, manipulative=False)
        return personality

    def hostility_toward_human(self, game: GameState) -> list[tuple[int, float]]:
        human = game.human_player
        return sorted(((owner, pressure) for owner, (turn, pressure) in self.threats.items()
                       if game.turn - turn <= self.cadence and pressure >= 26 and not game.players[owner].defeated
                       and not game.diplomacy.at_war(owner, human)), key=lambda item: (-item[1], item[0]))

    def take_hostility_warning(self, game: GameState) -> int | None:
        if game.automating_player or game.players[game.human_player].defeated or game.turn < self.last_hostility_warning + 4:
            return None
        for rival, _ in self.hostility_toward_human(game):
            if rival not in self.reported_threats:
                self.reported_threats.add(rival)
                self.last_hostility_warning = game.turn
                return rival
        return None

    def plan_war_attack(self, game: GameState, unit: Unit) -> CombatPlan | None:
        strategy = self.war_strategy_for(game, unit.owner)
        if strategy is None:
            return super().plan_war_attack(game, unit)
        player = game.players[unit.owner]
        if unit.owner not in self.personalities:
            financing = player.last_gold_per_turn - loan_payment_due(game, unit.owner)
            strategy = strategy.with_financing(player.gold, financing)
        reach = strategy.attack_range
        if unit.owner in self.personalities and strategy.offensive_bias > 0 and not self.uses_robust_policy(game, unit.owner):
            reach = max(8, reach)
        return plan_combat(game, unit, max_distance=reach, target_points=self._war_targets(game, unit, strategy))

    def _war_targets(self, game: GameState, unit: Unit, strategy: WarStrategy) -> frozenset[tuple[int, int]] | None:
        if strategy.offensive_bias == 0:
            cities = {city.id for city in game.cities if city.owner == unit.owner}
            return frozenset(point for point, claim in game.ownership.items() if claim in cities)
        if unit.owner in self.personalities:
            targets = siege_targets(game, unit, self.personality(game, unit.owner))
            active = self.campaign_planner.commitments.get(unit.owner) if self.campaign_planner is not None else None
            if (active is not None and not active.failed and active.deployment is not None
                    and active.deployment.target is not None and targets is not None):
                cities = {city.id for city in game.cities if city.owner == active.deployment.target}
                front = frozenset(point for point in targets if game.ownership.get(point) in cities)
                return front or targets
            return targets
        return None

    def _step_without_contacts(self, game: GameState, unit: Unit, plan: UnitPlan,
                               rng: Random) -> tuple[GameState, UnitPlan | None, tuple[MoveResult, ...]]:
        strategy = self.war_strategy_for(game, unit.owner) if self.campaign_enemies.get(unit.owner) else None
        if isinstance(plan, CombatPlan) and strategy is not None and land_soldier(game, unit):
            targets = self._war_targets(game, unit, strategy)
            game, combat = advance_combat_plan_state(game, unit, plan, rng=rng, target_points=targets)
            self.last_unit = combat.unit
            return game, combat.plan, () if combat.movement is None else (combat.movement,)
        return super()._step_without_contacts(game, unit, plan, rng)

    def play_movement(self, game: GameState, owner: int, *, rng: Random,
                      automated_human: bool = False, held_units: frozenset[int] = frozenset()) -> tuple[AIUnitTurn, ...]:
        if owner in self.personalities:
            rivals = frozenset(rival for rival in game.players[owner].contacts
                               if rival > 0 and not game.players[rival].defeated and game.diplomacy.at_war(owner, rival))
            if rivals != self.campaign_enemies.get(owner, frozenset()):
                self.campaign_enemies[owner] = rivals
                for unit in game.units:
                    if unit.owner == owner and land_soldier(game, unit):
                        unit.fortified = False
                        game, _ = self._clear(game, unit)
        active = self.campaign_planner.commitments.get(owner) if self.campaign_planner is not None else None
        recovery = self.uses_robust_policy(game, owner)
        if recovery:
            for unit, order in home_defense_orders(game, owner):
                if self.plans.get(unit.id) != order:
                    game, unit = self._clear(game, unit)
                    unit.defender_destination = order.path.destination
                    self.plans[unit.id] = order
                if order.path.steps:
                    unit.fortified = False
        if active is not None and not active.failed and active.plan.destination is not None:
            city = next((town for town in game.cities if town.owner == owner and town.id == active.plan.origin), None)
            if city is not None and not any((town.x, town.y) == active.plan.destination for town in game.cities):
                local = [unit for unit in game.units if unit.owner == owner and (unit.x, unit.y) == (city.x, city.y)]
                guards = [unit for unit in local if unit.escorting is None and can_defend_on_land(game, unit)]
                settlers = [unit for unit in local if unit.transported_by is None
                            and game.scenario.rules.units[unit.prototype].orders & UnitOrder.BUILD_CITY]
                ready = active.current < len(active.plan.steps) and active.plan.steps[active.current].kind == 'settle'
                if recovery and len(guards) >= 2 and any(can_escort_settler(game, unit) for unit in guards):
                    ready = True
                if settlers and ready:
                    settler = settlers[0]
                    if settler.settler_mission is None or settler.settler_mission.destination != active.plan.destination:
                        if settler.settler_mission is None or settler.settler_mission.escort is None:
                            settler.settler_mission = plan_settler(game, settler, preferred=active.plan.destination)
                            if settler.settler_mission.destination != active.plan.destination:
                                settler.settler_mission = None
                                active.failed = True
                else:
                    held_units |= frozenset(unit.id for unit in settlers if unit.settler_mission is None or unit.settler_mission.escort is None)
                    if len(guards) >= 2:
                        spare = next((unit for unit in guards if can_escort_settler(game, unit)), None)
                        if spare is not None:
                            self.plans[spare.id] = defend_in_place(spare)
        return super().play_movement(game, owner, rng=rng, automated_human=automated_human, held_units=held_units)

    def choose_plan_state(self, game: GameState, unit: Unit) -> tuple[GameState, UnitPlan | None]:
        rivals = self.campaign_enemies.get(unit.owner)
        if not rivals or not land_soldier(game, unit):
            return super().choose_plan_state(game, unit)
        point = unit.x, unit.y
        at_home = any(city.owner == unit.owner and (city.x, city.y) == point for city in game.cities)
        guards = sum(other.owner == unit.owner and (other.x, other.y) == point
                     and other.escorting is None and can_defend_on_land(game, other) for other in game.units)
        if at_home and guards <= 1 and can_defend_on_land(game, unit):
            return game, defend_in_place(unit)
        strategy = self.war_strategy_for(game, unit.owner)
        garrisons = 1 if strategy is None or strategy.offensive_bias >= 0.4 else 2
        defense = plan_city_defense(game, unit, garrisons)
        if defense is not None:
            return game, defense
        if game.scenario.rules.units[unit.prototype].attack > 0:
            attack = self.plan_war_attack(game, unit)
            if attack is not None:
                return game, attack
            if strategy is not None and strategy.offensive_bias > 0:
                reach = strategy.attack_range if self.uses_robust_policy(game, unit.owner) else max(8, strategy.attack_range)
                scouts = scout_front(game, unit, rivals, reach)
                if scouts is not None:
                    return game, scouts
        return game, plan_city_defense(game, unit, 2**31 - 1) or defend_in_place(unit)

    def _score(self, game: GameState, owner: int, role: str, prior: float, features: tuple[float, float, float],
               *, jitter: float = 0.0) -> float:
        if self.uses_robust_policy(game, owner):
            return REJECT if role == 'war' else (prior - 50) / 32 + jitter
        policy = self.policies.get(owner)
        if policy is None:
            code = self.handwritten.get(owner)
            if code is not None and code[0] in self.handwritten_upgrades:
                revised = upgrade_score(code[0], role, prior, features)
                if revised is not None:
                    return revised + jitter
            value = code_score(*code, role, prior, features) if code is not None else (prior - 50) / 32
            return value if value == REJECT else value + jitter

        if not self.measure:
            return policy.score(role, prior, features) + jitter
        terms = policy.terms(role, features)
        value = (max(0.0, min(100.0, prior)) - 50.0) / 32.0 + sum(terms, 0.0) + jitter
        if owner not in self.influence:
            self.influence[owner] = {"decisions": [0] * 13, "approved": [0] * 13, "weight_flips": [0] * 52}
        metrics = self.influence[owner]
        role_id = ROLES.index(role)
        metrics["decisions"][role_id] += 1
        metrics["approved"][role_id] += value > 0
        for offset, contribution in enumerate(terms):
            metrics["weight_flips"][role_id * 4 + offset] += (value - contribution > 0) != (value > 0)
        return value

    def _deal_score(self, brief: Briefing, deal: ExtendedDeal, prior: float, *, proposing: bool) -> float:
        owner = brief.owner
        other = deal.recipient if proposing else deal.requester
        role = f"{deal.kind}_{'proposal' if proposing else 'response'}"
        if deal.kind == "sponsor_war":
            role = f"joint_war_{'proposal' if proposing else 'response'}"
        action = (other, deal.opponent or 0, deal.gold, deal.city, deal.repayment, deal.duration)
        jitter = decision_jitter(brief.game, owner, role, action, self.decision_noise)
        features = terms_signal(brief.game, brief, deal, proposing)
        if owner in self.personalities:
            profile = self.personality(brief.game, owner)
            gold_value = features[0] if deal.kind == "loan" else features[2]
            jitter += treaty_emotion(brief, deal, profile, proposing=proposing, gold_value=gold_value)
        if deal.kind == "peace":
            prior += peace_terms_value(brief, other, features)
            if owner in self.personalities:
                jitter += war_weariness(brief, other)
        elif deal.kind == "defense" and owner in self.personalities:
            profile = self.personality(brief.game, owner)
            jitter -= 3.2 if profile.aggressive else 1.5
            if brief.game.turn < 24 and not brief.wars:
                jitter -= 1.2
        if self.uses_robust_policy(brief.game, owner):
            score = recovery_treaty_score(brief, deal, prior, features, proposing=proposing)
            return score + max(-0.2, min(0.2, jitter)) if score != REJECT else REJECT
        return self._score(brief.game, owner, role, prior, features, jitter=jitter)

    def _offers(self, brief: Briefing, viable_rivals: dict[int, float]) -> Iterator[tuple[ExtendedDeal, float]]:
        game, a = brief.game, brief.owner
        duration = min(18, game.scenario.rules.deal_duration)
        if duration <= 0:
            return
        unit = treaty_price_unit(brief)

        def price(reference: int) -> int:
            return round(reference * unit / REFERENCE_GOLD)

        def reserve(cash: int) -> int:
            return max(RESERVE, min(price(RESERVE), cash // 3))

        cash = game.players[a].gold
        treasury = min(brief.spendable_treasury, max(0, cash - reserve(cash)))
        broker = a in self.personalities and self.personality(game, a).manipulative and not self.uses_robust_policy(game, a)
        for b in brief.contacts:
            partner = game.players[b]
            if a not in partner.contacts:
                continue
            if b in brief.wars:
                if not game.diplomacy.locked_war(a, b):
                    yield from peace_offers(brief, b)
                continue
            if brief.proximity(a, b) <= 0:
                continue
            for gold in sorted({0, min(price(7), treasury), min(price(18), treasury)}):
                relative_price = gold * REFERENCE_GOLD / unit
                if not current_pact(game, a, b, DealKind.NON_AGGRESSION):
                    yield ExtendedDeal("non_aggression", a, b, gold, duration=duration), 53 - relative_price
                if not current_pact(game, a, b, DealKind.DEFENSIVE_PACT):
                    yield ExtendedDeal("defense", a, b, gold, duration=duration), 38 - relative_price
                if brief.wars and can_grant_access(game, a, b):
                    yield ExtendedDeal("passage", a, b, gold, duration=duration), 48 - relative_price
                for enemy in sorted(set(brief.wars) | viable_rivals.keys()) if not broker else ():
                    if enemy != b and enemy in partner.contacts and (
                        game.diplomacy.at_war(a, enemy) or viable_rivals.get(enemy, 0) > 0
                    ):
                        yield ExtendedDeal("joint_war", a, b, gold, opponent=enemy,
                                           duration=duration), 46 - relative_price
            yield from loan_offers(brief, b)

    def _response_prior(self, brief: Briefing, deal: ExtendedDeal, unit: int) -> float:
        game, a, b = brief.game, deal.requester, deal.recipient
        price = deal.gold * REFERENCE_GOLD / unit
        standing = game.diplomacy.standing(a) - 65
        if deal.kind == "joint_war":
            assert deal.opponent is not None
            return 38 + 12 * (brief.ratio(b, deal.opponent) - 1) + standing / 3 + price
        return {"passage": 34, "defense": 40, "non_aggression": 49}[deal.kind] + standing / 2 + price

    def _rate_response(self, proposer: Briefing, deal: ExtendedDeal, responding: dict[int, Briefing]) -> float:
        owner = deal.recipient
        if self.uses_robust_policy(proposer.game, owner) and deal.kind == 'sponsor_war':
            return REJECT
        if owner not in responding:
            responding[owner] = Briefing(proposer.game, owner)
        brief = responding[owner]
        if deal.kind in ("joint_war", "sponsor_war") and deal.opponent not in brief.wars:
            target = deal.opponent
            assert target is not None
            if owner in self.personalities:
                profile = self.personality(brief.game, owner)
                if profile.manipulative or opening_grace(brief.game, target):
                    return -1.0
                if rematch_pressure(brief, target, profile) is None:
                    return -1.0
                if deal.kind == "sponsor_war":
                    opportunity = campaign(brief, target, profile, known_frontiers(brief))
                    return self._sponsor_willingness(brief, deal, opportunity)
            elif deal.kind == "sponsor_war":
                return -1.0
        if deal.kind == "peace":
            if deal.gold < 0 and -deal.gold > peace_budget(brief):
                return -1.0
            prior = peace_response_prior(brief, deal.requester)
            return self._deal_score(brief, deal, prior, proposing=False)
        if deal.kind == "loan":
            quote = lender_quote(brief, deal)
            if quote is None or quote.repayment > deal.repayment:
                return -1.0
            return self._deal_score(brief, deal, loan_response_prior(brief, deal), proposing=False)
        if deal.gold < 0 and -deal.gold > brief.spendable_treasury:
            return -1.0
        unit = treaty_price_unit(brief) if deal.gold else REFERENCE_GOLD
        prior = self._response_prior(proposer, deal, unit)
        return self._deal_score(brief, deal, prior, proposing=False)

    def _campaign_score(self, brief: Briefing, rival: int, opportunity: Campaign) -> float:
        game, owner = brief.game, brief.owner
        balance = (opportunity.attack - opportunity.defense) / 25
        guarantee = brief.pact_risk(rival) / 4
        breach = float(current_pact(game, owner, rival, DealKind.NON_AGGRESSION))
        jitter = decision_jitter(game, owner, "war", (rival,), self.decision_noise)
        self.prospects["war"] += 1
        return self._score(game, owner, "war", opportunity.pressure + 29,
                           (balance - guarantee, brief.net_gold / 16, breach), jitter=jitter)

    def _sponsor_willingness(self, brief: Briefing, deal: ExtendedDeal, opportunity: Campaign | None) -> float:
        if opportunity is None or not opportunity.attack or opportunity.pressure + deal.gold < 28:
            return -1.0
        assert deal.opponent is not None
        confidence = (brief.game.diplomacy.standing(deal.requester) - 65) / 60
        score = self._campaign_score(brief, deal.opponent, opportunity)
        return score if score == REJECT else 0.9 + score + deal.gold / 15 + confidence

    def _live_campaigns(
        self, brief: Briefing, profile: LeaderPersonality, frontiers: dict[int, list[Tile]], availability: float,
    ) -> dict[int, float]:
        game, owner = brief.game, brief.owner
        viable = {}
        self.threats.pop(owner, None)
        for rival in brief.contacts:
            opportunity = campaign(brief, rival, profile, frontiers)
            if opportunity is None:
                continue
            pressure = opportunity.pressure
            if game.is_human_controlled(game.players[rival]) and game.turn >= 14:
                self.threats[owner] = game.turn, pressure
            if not opportunity.attack or opening_grace(game, rival):
                continue
            if brief.wars and (len(brief.wars) >= 2 or not first_human_conflict(game, rival)
                               or opportunity.attack < 4 or pressure < 45):
                continue
            gain = self._campaign_score(brief, rival, opportunity)
            if gain == REJECT:
                continue
            chance = min(0.8, max(0.0, (pressure - 21) / 78) * max(0.35, min(1.65, 1 + gain / 3)))
            if war_draw(game, owner, rival, "start campaign") < chance * availability:
                viable[rival] = 2.8 + max(-0.45, min(1.4, gain)) + pressure / 62
        return viable

    def _sponsorship(
        self, brief: Briefing, frontiers: dict[int, list[Tile]], availability: float,
    ) -> StrategicOffer | None:
        game, owner = brief.game, brief.owner
        if game.turn < 7 or (game.turn + owner) % 8 != 0 or availability == 0:
            return None
        neighbors = {rival for rival, tiles in frontiers.items()
                     if any(brief.nearby(tile, brief.centers[owner]) for tile in tiles)
                     and rival not in brief.wars}
        best: tuple[float, ExtendedDeal] | None = None
        for partner in sorted(neighbors & self.personalities.keys()):
            if self.uses_robust_policy(game, partner):
                continue
            recipient = Briefing(game, partner)
            role = self.personality(game, partner)
            if recipient.wars or role.manipulative:
                continue
            targets = known_frontiers(recipient)
            for rival in sorted(neighbors & targets.keys()):
                if opening_grace(game, rival):
                    continue
                opportunity = campaign(recipient, rival, role, targets)
                if opportunity is None or not opportunity.attack:
                    continue
                payment = min(max(0, game.players[owner].gold - 5), max(0, round((55 - opportunity.pressure) / 2)))
                deal = ExtendedDeal("sponsor_war", owner, partner, payment, opponent=rival)
                try:
                    validate_extended_deal(game, deal)
                except ValueError:
                    continue
                willingness = self._sponsor_willingness(recipient, deal, opportunity)
                if willingness <= 0:
                    continue
                chance = min(0.55, max(0.0, (opportunity.pressure - 20) / 100) * (1.35 + willingness / 3))
                if war_draw(game, partner, rival, "sponsored campaign") >= chance * availability:
                    continue
                appeal = self._deal_score(brief, deal, 69 + min(20, opportunity.defense) - payment, proposing=True)
                if appeal > 0 and (best is None or appeal > best[0]):
                    best = appeal, deal
        return StrategicOffer(best[0], treaty=best[1]) if best is not None else None

    def _execute_treaty(self, game: GameState, deal: ExtendedDeal, rng: Random) -> GameState:
        game = execute_extended_deal(game, deal, rng=rng)
        self._record_agreement(game, deal)
        return game

    def _record_agreement(self, game: GameState, deal: ExtendedDeal) -> None:
        if game.autopilot_mode and game.human_player in (deal.requester, deal.recipient):
            city_name = next((city.name for city in game.cities if city.id == abs(deal.city) - 1), None) if deal.city else None
            self.observed_agreements.append((deal, city_name))
        self.events[deal.kind] += 1
        if deal.kind == "loan":
            record_loan(self.events, deal)
        if deal.kind != "peace":
            return
        if deal.gold:
            self.events["peace_gold_from_proposer" if deal.gold > 0 else "peace_gold_from_recipient"] += 1
            self.events["peace_gold_transferred"] += abs(deal.gold)
        if deal.city:
            self.events["peace_city_from_proposer" if deal.city > 0 else "peace_city_from_recipient"] += 1
        if not (deal.city or deal.gold):
            self.events["peace_white"] += 1

    def _execute_ai_trade(self, game: GameState, deal: TradeDeal) -> GameState:
        game = super()._execute_ai_trade(game, deal)
        if game.autopilot_mode and game.human_player in (deal.proposer, deal.recipient):
            self.observed_agreements.append((deal, None))
        return game

    def negotiate_treaty(self, game: GameState, deal: ExtendedDeal, *, rng: Random) -> GameState | None:
        validate_extended_deal(game, deal)
        if game.is_human_controlled(game.players[deal.recipient]):
            raise ValueError("The recipient must be AI-controlled")
        if not self.accepts_treaty(game, deal):
            return None
        return self._execute_treaty(game, deal, rng)

    def accepts_treaty(self, game: GameState, deal: ExtendedDeal, *, review_war: bool = True) -> bool:
        score = self._rate_response(Briefing(game, deal.requester), deal, {})
        return (score > 0
                and (self.campaign_planner is None or self.campaign_planner.assess_offer(game, deal.recipient, deal, score))
                and (not review_war or self.war_forecaster is None or deal.kind != 'peace'
                     or self.war_forecaster.approve(game, deal.recipient, deal.requester, deal)))

    def accepts_trade_peace(self, game: GameState, deal: TradeDeal) -> bool:
        return self.war_forecaster is None or self.war_forecaster.approve(game, deal.recipient, deal.proposer, deal)

    def agree_to_trade(self, game: GameState, *, counteroffer: TradeDeal | None = None) -> GameState:
        pending = self.pending_trade
        if not isinstance(pending, TreatyOffer):
            return super().agree_to_trade(game, counteroffer=counteroffer)
        session = self._active_trade_session(game)
        if session.agreed or counteroffer is not None:
            raise ValueError('The current treaty offer can be accepted or declined')
        game = self._execute_treaty(game, pending.treaty, session.rng)
        session.game = game
        session.agreed = True
        return game

    def respond_to_trade(self, game: GameState, *, accept: bool) -> tuple[AIUnitTurn, ...] | AITradePause:
        waiting = self.pending_trade
        result = super().respond_to_trade(game, accept=accept)
        if self.campaign_planner is not None and waiting is not None:
            self.campaign_planner.diplomacy_result(self.last_game or game, waiting.offer.proposer, accept)
        return result

    def _apply_strategic_offer(self, game: GameState, owner: int, action: StrategicOffer, rng: Random,
                               *, recheck: bool) -> tuple[GameState, WarDeclaration | None, bool | None]:
        """Use the rules and the recipient's policy to resolve a proposed step."""
        try:
            if action.war is not None:
                game, declaration = declare_war_state(game, owner, action.war, rng=rng)
                self.events['war'] += 1
                return game, declaration, True
            deal = action.treaty
            if deal is not None:
                validate_extended_deal(game, deal)
                if game.is_human_controlled(game.players[deal.recipient]):
                    self._human_proposal = TreatyOffer(to_trade(deal), deal)
                    return game, None, None
                if recheck and not self.accepts_treaty(game, deal, review_war=False):
                    return game, None, False
                if deal.kind == 'sponsor_war':
                    game, declaration = sponsor_war_state(game, deal, rng=rng)
                    self._record_agreement(game, deal)
                    return game, declaration, True
                return self._execute_treaty(game, deal, rng), None, True
            embargo = action.embargo
            assert embargo is not None
            validate_deal(game, embargo)
            self.events['embargo'] += 1
            if game.is_human_controlled(game.players[embargo.recipient]):
                self._human_proposal = AITradePause(embargo)
                return game, None, None
            return self._execute_ai_trade(game, embargo), None, True
        except ValueError:
            if not recheck:
                raise
            return game, None, False

    def evaluate_strategy(self, game: GameState, player: Player, *, rng: Random,
                          automated_human: bool) -> tuple[GameState, Player, StrategyUpdate | None]:
        owner = player.civilization
        policy = self.policies.get(owner)
        if (not game.diplomacy.experimental
                or (policy is None and owner not in self.handwritten and not self.uses_robust_policy(game, owner))
                or game.is_human_controlled(player)):
            return super().evaluate_strategy(game, player, rng=rng, automated_human=automated_human)
        if self.policy_audit is not None:
            self._change_policies(game, set(self.policy_audit.enforce_capacity(game)))
        recovery = self.uses_robust_policy(game, owner)
        planner = self.campaign_planner
        war_forecaster = self.war_forecaster
        options: list[StrategicOffer] = []
        preferred = None
        continuation = None
        passage_after_peace = None
        declaration = None
        profile = self.personality(game, owner) if owner in self.personalities else None
        cadence = min(2, self.cadence) if profile is not None and game.turn < 26 else self.cadence
        diplomacy_due = game.turn == 0 or (game.turn + owner) % cadence == 0
        if diplomacy_due:
            if profile is not None:
                game = territorial_contacts(game, owner)
            brief = Briefing(game, owner)
            war_checks: dict[int, tuple[float, str]] = {}
            viable_rivals: dict[int, float] = {}
            sponsored = None
            if recovery:
                self._recovery_positions[owner] = brief.recovery
                self.threats.pop(owner, None)
            elif profile is not None and (not profile.manipulative or planner is not None):
                frontiers = known_frontiers(brief)
                availability = war_opportunity(game, self.aggressiveness) * self.aggressiveness.campaign_multiplier
                if profile.manipulative:
                    sponsored = self._sponsorship(brief, frontiers, availability)
                else:
                    viable_rivals = self._live_campaigns(brief, profile, frontiers, availability)
            plan = None
            previous_goal = self.remaining_goals.pop(owner, None)
            if planner is not None:
                if profile is not None or recovery:
                    war_checks = {rival: (40 * viable_rivals.get(rival, 0), 'local campaign') for rival in brief.contacts}
                plan = preferred_plan(brief, previous_goal, self.decision_noise, war_checks)
            if plan is not None:
                self.strategic_plans[owner] = plan
            else:
                self.strategic_plans.pop(owner, None)
            goal, steps = plan if plan is not None else (None, ())
            step = steps[0] if steps else ''
            plan_bias = min(0.6, goal.score / 80) if goal is not None else 0.0
            for enemy in brief.contacts if profile is None and not recovery else ():
                if enemy in brief.wars:
                    continue
                prior, _ = war_checks[enemy] if enemy in war_checks else brief.offensive_position(enemy)
                if prior <= 0:
                    continue
                breach = 75 if current_pact(game, owner, enemy, DealKind.NON_AGGRESSION) else 0
                balance = local_balance(brief, owner, enemy)
                # Account for known defensive commitments in the score as well as the readiness gate.
                guarantee = brief.pact_risk(enemy) / 4
                jitter = decision_jitter(game, owner, "war", (enemy,), self.decision_noise)
                gain = self._score(game, owner, "war", prior, (balance - guarantee, brief.net_gold / 16, breach / 75),
                                   jitter=jitter)
                if goal is not None and step == WAR and goal.partner == enemy:
                    gain += plan_bias
                self.prospects["war"] += 1
                if gain > 0:
                    viable_rivals[enemy] = gain
            offers = []
            planned_kind = {PEACE: 'peace', PASSAGE: 'passage', ALLIANCE: 'joint_war'}.get(step)
            responding: dict[int, Briefing] = {}
            for deal, prior in self._offers(brief, viable_rivals) if brief.contacts and sponsored is None else ():
                human_recipient = game.is_human_controlled(game.players[deal.recipient])
                if deal.kind == "loan" and not human_recipient:
                    quote = price_loan_request(brief, deal, responding, self.events)
                    if quote is None:
                        continue
                    deal, prior = quote, loan_proposal_prior(brief, quote)
                try:
                    validate_extended_deal(game, deal)
                except ValueError:
                    continue
                gain = self._deal_score(brief, deal, prior, proposing=True)
                follows_plan = (goal is not None and deal.recipient == goal.partner
                                and deal.kind == planned_kind
                                and (step != ALLIANCE or deal.opponent == goal.enemy))
                if follows_plan:
                    gain += plan_bias
                self.prospects[deal.kind] += 1
                if gain <= 0:
                    continue
                if planner is not None or human_recipient or self._rate_response(brief, deal, responding) > 0:
                    offers.append(RatedOffer(deal, gain))
            best_war = max(viable_rivals.items(), key=lambda item: item[1], default=None)
            best_deal = max(offers, key=lambda item: item.proposal, default=None)
            embargo = plan_embargo(brief, goal) if sponsored is None and goal is not None and step == EMBARGO else None
            if sponsored is not None:
                preferred = sponsored
            elif embargo is not None:
                preferred = StrategicOffer(plan_bias, embargo=embargo)
            elif best_deal is not None and (best_war is None or best_deal.proposal >= best_war[1]):
                preferred = StrategicOffer(best_deal.proposal, treaty=best_deal.deal)
            elif best_war is not None:
                preferred = StrategicOffer(best_war[1], war=best_war[0])
            if goal is not None and len(steps) > 1:
                continuation = goal, planned_kind
                if goal.kind == PASSAGE and steps[:2] == (PEACE, PASSAGE):
                    passage_after_peace = goal.partner
            if planner is not None or war_forecaster is not None:
                options.extend(StrategicOffer(offer.proposal, treaty=offer.deal) for offer in offers)
                options.extend(StrategicOffer(score, war=rival) for rival, score in viable_rivals.items())
                if sponsored is not None:
                    options.append(sponsored)
                if embargo is not None:
                    options.append(StrategicOffer(plan_bias, embargo=embargo))
        action = preferred
        if recovery and not diplomacy_due:
            self._recovery_positions[owner] = Briefing(game, owner).recovery
        if planner is not None:
            action = planner.select(game, owner, options, preferred, self.decision_noise,
                                    passage_after_peace=passage_after_peace, recovery=recovery)
            active = planner.commitments.get(owner)
            if active is not None and not active.failed and active.queue is not None:
                city_id, choice = active.queue
                city = next((town for town in game.cities if town.owner == owner and town.id == city_id), None)
                if city is not None:
                    choice.apply(city)
        if action is not None and war_forecaster is not None:
            action = war_forecaster.choose(game, owner, action, options if planner is None else [])
            if action is None and planner is not None:
                planner.diplomacy_result(game, owner, False)
        if action is not None:
            game, declaration, accepted = self._apply_strategic_offer(game, owner, action, rng, recheck=planner is not None)
            if accepted is not None and planner is not None:
                planner.diplomacy_result(game, owner, accepted)
            if accepted and continuation is not None and action.treaty is not None:
                goal, kind = continuation
                if action.treaty.recipient == goal.partner and action.treaty.kind == kind:
                    self.remaining_goals[owner] = goal
        elif diplomacy_due:
            self.events['wait'] += 1
        game, updated, strategy = reevaluate_priorities_state(
            game, game.players[owner], rng=rng, automated_human=automated_human, opportunistic_wars=False,
        )
        if declaration is not None:
            strategy = (replace(strategy, declaration=declaration) if strategy is not None
                        else StrategyUpdate(updated.strategic_priorities, (), declaration))
        return game, updated, strategy


def configure_league_ai(game: GameState, ai: CivilizationAI, catalogue: Path,
                        agents: Iterable[str]) -> LeagueCivilizationAI:
    names = {game.scenario.civilizations[player.civilization].name.casefold(): player.civilization
             for player in game.players if player.included and not player.barbarian}
    assignments: dict[int, int] = {}
    for agent in agents:
        name, separator, policy = agent.rpartition("=")
        name, policy = name.strip(), policy.strip()
        if not separator or name.casefold() not in names or not policy.isdecimal():
            raise ValueError(f"Unknown civilization or policy ID in {agent!r}")
        owner = names[name.casefold()]
        if owner in assignments or game.is_human_controlled(game.players[owner]):
            raise ValueError(f"Choose one policy per AI-controlled civilization: {name}")
        assignments[owner] = int(policy)
    policies = load_policies(catalogue, set(assignments.values()))
    result = LeagueCivilizationAI(
        plans=ai.plans, strategy_updates=ai.strategy_updates,
        policies={owner: policies[policy] for owner, policy in assignments.items()},
    )
    result.bind_harbor_policies(game)
    return result
