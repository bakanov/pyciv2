"""Civilization-level STRIPS planning with matched Rust campaign forecasts."""
from dataclasses import dataclass, field
import json
from math import isfinite
import os
from pathlib import Path
import shutil
import subprocess
from collections.abc import Iterable
from time import perf_counter

from openciv3.building_rules import BuildingEffect
from openciv3.cities import City
from openciv3.city_economy import city_food, city_production
from openciv3.city_growth import forecast_growth
from openciv3.corruption import corruption_levels
from openciv3.extended_deals import ExtendedDeal
from openciv3.game_state import GameState
from openciv3.hydrology import Hydrology
from openciv3.inflows import WealthRule
from openciv3.player_economy import loan_payment_due, player_commerce
from openciv3.production_cost import city_building_cost, city_unit_cost
from openciv3.production_eligibility import can_build, can_train
from openciv3.research import available_technologies, remaining_research_cost, select_research
from openciv3.trade_network import TradeNetwork
from openciv3.trading import TradeDeal
from openciv3.unit_entry import can_defend_on_land, can_escort_settler
from openciv3.unit_missions import reserved_settlements
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitOrder

from .campaign_projection import CampaignProjection, Point, Survey, point, project_campaign
from .decision_noise import decision_jitter
from .diplomacy_planner import Operator, symbolic_paths
from .production_ai import PRODUCTION_REVIEW_INTERVAL, ProductionChoice, recovery_can_queue, recovery_preserve_guard_order

MAX_CANDIDATES = 12


@dataclass(frozen=True)
class StrategicOffer:
    score: float
    war: int | None = None
    treaty: ExtendedDeal | None = None
    embargo: TradeDeal | None = None

    @property
    def partner(self) -> int:
        if self.treaty is not None:
            return self.treaty.recipient
        if self.embargo is not None:
            return self.embargo.recipient
        assert self.war is not None
        return self.war

    @property
    def target(self) -> int | None:
        if self.treaty is not None:
            return self.treaty.opponent
        return None if self.embargo is None else self.embargo.embargo_target

    @property
    def kind(self) -> str:
        if self.treaty is not None:
            return self.treaty.kind
        return 'embargo' if self.embargo is not None else 'war'

    @property
    def key(self) -> tuple:
        if self.treaty is not None:
            return self.kind, self.partner, self.target, self.treaty.gold, self.treaty.city, self.treaty.repayment
        return self.kind, self.partner, self.target


@dataclass(frozen=True)
class Step:
    kind: str
    city: int | None = None
    choice: ProductionChoice | None = None
    technology: int | None = None
    gold: int = 0
    destination: Point | None = None
    offer: StrategicOffer | None = None
    defensive: bool = False
    target: int | None = None

    def for_projection(self, model: CampaignProjection, acceptance: int) -> dict:
        result: dict = {'kind': self.kind}
        if self.kind == 'produce':
            assert self.choice is not None
            catalog = model.units if self.choice.kind == 'unit' else model.buildings
            result.update(site=model.towns[self.city], order={'kind': self.choice.kind, 'id': catalog[self.choice.index]})
        elif self.kind == 'research':
            result['technology'] = model.technologies[self.technology]
        elif self.kind == 'reserve':
            result.update(gold=self.gold, site=model.towns.get(self.city))
        elif self.kind == 'settle':
            result['site'] = model.sites[self.destination]
        elif self.kind == 'deploy':
            result.update(defending=self.defensive, target=model.players[self.target] if self.target is not None else None)
        elif self.kind == 'negotiate':
            offer = self.offer
            assert offer is not None
            terms = {'kind': offer.kind, 'partner': model.players[offer.partner], 'acceptance': acceptance}
            if offer.target is not None:
                terms['enemy'] = model.players[offer.target]
            if offer.treaty is not None:
                deal = offer.treaty
                city = (model.towns[abs(deal.city) - 1] + 1) * (1 if deal.city > 0 else -1) if deal.city else 0
                terms.update(gold=deal.gold, city=city, repayment=deal.repayment, duration=deal.duration)
            elif offer.embargo is not None:
                terms['gold'] = offer.embargo.gives.gold - offer.embargo.receives.gold
            result['deal'] = terms
        return result


@dataclass(frozen=True)
class Plan:
    goal: str
    steps: tuple[Step, ...] = ()
    origin: int | None = None
    destination: Point | None = None


@dataclass
class Commitment:
    plan: Plan
    review_turn: int
    wars: frozenset[int]
    current: int = 0
    awaiting: bool = False
    failed: bool = False
    reserve: int | None = None
    queue: tuple[int, ProductionChoice] | None = None
    deployment: Step | None = None

    def remaining(self) -> Plan:
        stance = (self.deployment,) if self.deployment is not None else ()
        return Plan(self.plan.goal, stance + self.plan.steps[self.current:], self.plan.origin, self.plan.destination)


@dataclass
class CampaignPlanner:
    executable: str
    commitments: dict[int, Commitment] = field(default_factory=dict)
    rejected: dict[tuple[int, tuple], int] = field(default_factory=dict)
    reviews: dict[int, dict] = field(default_factory=dict)
    failures: int = 0
    last_error: str = ''

    @staticmethod
    def discover() -> 'CampaignPlanner | None':
        configured = os.environ.get('OPENCIV3_CAMPAIGN_PLAN')
        if configured == '0':
            return None
        root = Path(__file__).resolve().parents[2]
        name = 'campaign_plan.exe' if os.name == 'nt' else 'campaign_plan'
        candidates = [configured] if configured else [str(root / 'build' / name),
                     str(root.parent / 'OpenCiv3-Diplomacy-Sim' / 'target' / 'release' / name), name]
        return next((CampaignPlanner(path) for candidate in candidates
                     if (path := shutil.which(candidate)) is not None), None)

    def run(self, request: dict) -> list[dict] | None:
        try:
            result = subprocess.run([self.executable], input=json.dumps(request), encoding='utf-8',
                                    capture_output=True, check=True, timeout=1.2)
            evaluations = json.loads(result.stdout)
            if len(evaluations) == len(request['plans']) and all(
                    isfinite(item['score']) and len(item['outcomes']) == 3 for item in evaluations):
                return evaluations
            raise ValueError('The forecast worker returned an incomplete comparison')
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
            self.failures += 1
            self.last_error = error.stderr.strip()[:400] if isinstance(error, subprocess.CalledProcessError) else str(error)
        return None

    def select(self, game: GameState, owner: int, offers: list[StrategicOffer], preferred: StrategicOffer | None,
               noise: float, *, passage_after_peace: int | None = None, recovery: bool = False) -> StrategicOffer | None:
        if preferred is not None and self.rejected.get((owner, preferred.key), 0) > game.turn:
            preferred = None
        own = [city for city in game.cities if city.owner == owner and city.size]
        if not own:
            self.commitments.pop(owner, None)
            return preferred
        previous = self.commitments.get(owner)
        wars = frozenset(other for other in game.players[owner].contacts if game.diplomacy.at_war(owner, other))
        if previous is not None and (previous.review_turn > game.turn and not previous.failed and previous.wars == wars):
            return preferred if previous.plan.goal == 'ordinary policy' else self.act(game, owner, previous, recovery=recovery)
        if previous is None and (game.turn + owner) % PRODUCTION_REVIEW_INTERVAL and not wars:
            return preferred
        self.rejected = {key: retry for key, retry in self.rejected.items() if retry > game.turn}
        started = perf_counter()
        survey = Survey(game, owner)
        candidates = [Plan('continue current orders')]
        if previous is not None and not previous.failed and (previous.current < len(previous.plan.steps) or previous.deployment is not None):
            candidates.append(previous.remaining())
        domestic = domestic_plans(survey, wars, recovery=recovery)
        available = [offer for offer in offers if (owner, offer.key) not in self.rejected]
        diplomacy = diplomatic_plans(wars, available)
        loan = max((offer for offer in available if offer.kind == 'loan'), key=lambda offer: offer.score, default=None)
        investment = next((plan for plan in domestic if plan.goal in ('fund a colony before departure', 'press a local front')), None)
        if loan is not None and investment is not None:
            work = investment.steps[1:] if investment.steps[0].kind == 'reserve' else investment.steps
            diplomacy.insert(0, Plan('finance ' + ('a colony' if investment.destination else 'the front'),
                                     (Step('negotiate', offer=loan), *work), investment.origin, investment.destination))
            diplomacy = diplomacy[:5]
        if passage_after_peace is not None and game.scenario.rules.deal_duration > 0:
            peace = next((offer for offer in sorted(offers, key=lambda offer: -offer.score)
                          if offer.kind == 'peace' and offer.partner == passage_after_peace
                          and (owner, offer.key) not in self.rejected), None)
            passage = StrategicOffer(0.0, treaty=ExtendedDeal('passage', owner, passage_after_peace,
                                      duration=min(18, game.scenario.rules.deal_duration)))
            if peace is not None and (owner, passage.key) not in self.rejected:
                actions = [('end the war', set(), 'peace', Step('negotiate', offer=peace)),
                           ('request the corridor', {'peace'}, 'passage', Step('negotiate', offer=passage))]
                diplomacy.insert(0, Plan('make peace and obtain passage', grounded(set(), {'passage'}, actions)[0]))
                diplomacy = diplomacy[:5]
        candidates.extend(domestic[:MAX_CANDIDATES - len(candidates) - len(diplomacy)])
        candidates.extend(diplomacy)
        candidates = list(dict.fromkeys(candidates))[:MAX_CANDIDATES]
        partners = list(dict.fromkeys(value for plan in candidates for step in plan.steps
                                      for value in ((step.offer.partner, step.offer.target) if step.offer is not None
                                                    else (step.target,)) if value is not None))
        steps = [step for plan in candidates for step in plan.steps]
        required_cities = [step.city for step in steps if step.city is not None]
        required_cities.extend(abs(step.offer.treaty.city) - 1 for step in steps if step.offer is not None
                               and step.offer.treaty is not None and step.offer.treaty.city)
        model = project_campaign(survey, (plan.destination for plan in candidates if plan.destination is not None),
                                 partners, required_cities)
        valid, encoded = [], []
        for plan in candidates:
            try:
                commands = [step.for_projection(model, acceptance(game, owner, step.offer)) for step in plan.steps]
            except KeyError:
                continue  # The relevant city or opponent is outside this forecast's known sites.
            valid.append(plan)
            encoded.append(commands)
        corrupt = corruption_levels(game, owner=owner)
        outputs = {city.id: max(1, city_production(game, city, corrupt[city.id]).useful) for city in survey.own}
        science = max(1, player_commerce(game, game.players[owner]).beakers)
        turns = max(28, min(72, max((estimated_duration(game, owner, plan, outputs, science) for plan in valid), default=0) + 10))
        request = {**model.request, 'turns': turns, 'seed': game.seed ^ (game.turn << 11) ^ owner, 'plans': encoded}
        sent = perf_counter()
        results = self.run(request) if len(valid) > 1 else None
        if results is None:
            self.commitments[owner] = Commitment(Plan('ordinary policy'), game.turn + PRODUCTION_REVIEW_INTERVAL, wars)
            return preferred
        ongoing = previous.remaining() if previous is not None and not previous.failed else None

        def rank(index: int) -> float:
            plan = valid[index]
            continuation = 2.0 if plan == ongoing and plan.steps else 0.0
            prior = sum(max(-1.0, min(2.0, step.offer.score)) for step in plan.steps if step.offer is not None)
            jitter = 8 * decision_jitter(game, owner, 'campaign plan', (index,), noise)
            evaluation = results[index]
            score = evaluation['score']
            if recovery and (samples := evaluation['outcomes']):
                # The default forecast averages most of the upside. A weak
                # empire cannot readily replace a lost town or disbanded army.
                downside = min(sample['score'] for sample in samples)
                losses = max(max(0, len(own) - sample['cities']) for sample in samples)
                disbands = max(sample['disbands'] for sample in samples)
                score = 0.65 * score + 0.35 * downside - 8 * losses - 2 * disbands
            return score + continuation + prior + jitter

        index = max(range(len(valid)), key=rank)
        selected = valid[index]
        self.reviews[owner] = {'turn': game.turn, 'goal': selected.goal, 'index': index, 'turns': turns,
                               'steps': [step.kind for step in selected.steps],
                               'snapshot_ms': round(1000 * (sent - started), 1),
                               'forecast_ms': round(1000 * (perf_counter() - sent), 1),
                               'alternatives': [{'goal': plan.goal, **item} for plan, item in zip(valid, results)]}
        if selected == ongoing and previous is not None:
            previous.review_turn = game.turn + PRODUCTION_REVIEW_INTERVAL
            previous.wars = wars
            return self.act(game, owner, previous, recovery=recovery)
        active = Commitment(selected, game.turn + PRODUCTION_REVIEW_INTERVAL, wars)
        self.commitments[owner] = active
        return self.act(game, owner, active, recovery=recovery)

    def act(self, game: GameState, owner: int, active: Commitment, *, recovery: bool = False) -> StrategicOffer | None:
        player = game.players[owner]
        active.reserve = None
        active.queue = None
        while active.current < len(active.plan.steps):
            step = active.plan.steps[active.current]
            city = next((town for town in game.cities if town.owner == owner and town.id == step.city), None)
            assert step.city is None or step.kind in ('reserve', 'produce')
            if step.city is not None and city is None:
                active.failed = True
                break
            if step.kind == 'reserve' and player.gold < step.gold:
                active.reserve = step.gold
                if city is not None and (not recovery or not recovery_preserve_guard_order(game, city)):
                    active.queue = city.id, ProductionChoice('wealth', None, 0)
                break
            if step.kind == 'produce':
                assert city is not None and step.choice is not None and step.choice.index is not None
                choice = step.choice
                if choice.kind == 'building' and any(item.building == choice.index for item in city.buildings):
                    active.current += 1
                    continue
                allowed = can_train(game, city, choice.index) if choice.kind == 'unit' else can_build(game, city, choice.index)
                if not allowed or (recovery and not recovery_can_queue(
                        game, city, choice, protecting_expansion=active.plan.destination is not None)):
                    active.failed = True
                    break
                active.queue = city.id, choice
                break
            if step.kind == 'research' and step.technology not in player.known_technologies:
                if player.researching != step.technology:
                    if ((recovery and player.researching is not None and player.beakers > 0)
                            or step.technology not in available_technologies(game, player)):
                        active.failed = True
                        break
                    game.players[owner] = select_research(game, player, step.technology)
                break
            if step.kind == 'deploy':
                active.deployment = step
            if step.kind == 'settle':
                destination = next((town for town in game.cities if point(town) == step.destination), None)
                if destination is None:
                    if not any(unit.owner == owner and game.scenario.rules.units[unit.prototype].orders & UnitOrder.BUILD_CITY
                               for unit in game.units):
                        active.failed = True
                    break
                if destination.owner != owner:
                    active.failed = True
                    break
            if step.kind == 'negotiate':
                if not active.awaiting:
                    active.awaiting = True
                    return step.offer
                break
            active.current += 1
        return None

    def diplomacy_result(self, game: GameState, owner: int, accepted: bool) -> None:
        active = self.commitments.get(owner)
        if active is None or not active.awaiting:
            return
        active.awaiting = False
        if accepted:
            active.current += 1
            active.wars = frozenset(other for other in game.players[owner].contacts if game.diplomacy.at_war(owner, other))
        else:
            offer = active.plan.steps[active.current].offer
            if offer is not None:
                self.rejected[owner, offer.key] = game.turn + 2 * PRODUCTION_REVIEW_INTERVAL
            active.failed = True

    def assess_offer(self, game: GameState, owner: int, deal: ExtendedDeal, prior: float) -> bool:
        """Compare keeping an existing plan with honoring these exact terms."""
        survey = Survey(game, owner)
        if not survey.own:
            return True
        active = self.commitments.get(owner)
        continuation = active.remaining() if active is not None and not active.failed else Plan('continue current orders')
        # Another negotiation is not signed just because it features in the plan.
        steps = [step for step in continuation.steps if step.kind != 'negotiate']
        other = deal.recipient if deal.requester == owner else deal.requester
        partners = [other]
        if deal.opponent is not None:
            partners.append(deal.opponent)
        required_cities = [step.city for step in steps if step.city is not None]
        if deal.city:
            required_cities.append(abs(deal.city) - 1)
        model = project_campaign(survey, () if continuation.destination is None else (continuation.destination,),
                                 partners, required_cities)
        offer = {'kind': deal.kind, 'gold': deal.gold, 'repayment': deal.repayment, 'duration': deal.duration,
                 'acceptance': 100, 'incoming': deal.recipient == owner}
        try:
            offer['partner'] = model.players[other]
            if deal.opponent is not None:
                offer['enemy'] = model.players[deal.opponent]
            if deal.city:
                offer['city'] = (model.towns[abs(deal.city) - 1] + 1) * (1 if deal.city > 0 else -1)
        except KeyError:
            return True  # Retain the policy assessment if the relevant city is outside the visible campaign.
        hold = []
        for step in steps:
            try:
                hold.append(step.for_projection(model, 100))
            except KeyError:
                break
        # The terms disclose what the proposer is offering to pay now.
        partner = model.request['scenario']['civilizations'][offer['partner']]
        pledged = (-deal.gold if deal.kind == 'loan' else deal.gold) if deal.requester == other else (
            deal.gold if deal.kind == 'loan' else -deal.gold)
        partner['gold'] = max(partner['gold'], pledged)
        turns = min(72, max(24, deal.duration + 8, 40 if steps else 0))
        results = self.run({**model.request, 'turns': turns, 'seed': game.seed ^ (game.turn << 11) ^ owner,
                            'plans': [hold, [{'kind': 'negotiate', 'deal': offer}, *hold[:7]]]})
        if results is None:
            return True
        return any(run['accepted_deals'] for run in results[1]['outcomes']) and (
            results[1]['score'] + min(6.0, max(0.0, prior) * 2) >= results[0]['score'] - 0.5)

    def completed(self, production: tuple[tuple[int, str, int], ...], cuts: tuple[int, ...]) -> None:
        finished = set(production)
        for owner, active in self.commitments.items():
            if owner in cuts:
                active.failed = True
            if active.queue is not None:
                city, choice = active.queue
                if (city, choice.kind, choice.index) in finished:
                    active.current += 1
                    active.queue = None


def acceptance(game: GameState, owner: int, offer: StrategicOffer | None) -> int:
    if offer is None or offer.war is not None:
        return 100
    deal = offer.treaty
    trust = game.diplomacy.standing(owner) - 65
    confidence = 55 + trust // 3
    if deal is not None:
        if deal.kind == 'loan':
            confidence += 8 * (deal.repayment - deal.gold) // max(1, deal.gold) - 8
        else:
            scale = max(5, game.players[owner].gold // 8)
            confidence += max(-18, min(18, deal.gold * 9 // scale))
            if deal.city:
                confidence += 15 if deal.city > 0 else -15
    if game.is_human_controlled(game.players[offer.partner]):
        confidence -= 10
    return max(25, min(79, confidence))


def grounded(facts: set[str], target: set[str], actions: list[tuple[str, set[str], str, Step]]) -> list[tuple[Step, ...]]:
    lookup = {name: step for name, _, _, step in actions}
    operators = [Operator(name, needs, {gives}, set()) for name, needs, gives, _ in actions]
    return [tuple(lookup[name] for name in path) for path in symbolic_paths(facts, operators, target, alternatives=True) if path]


def unit_step(city: City, index: int) -> Step:
    return Step('produce', city.id, ProductionChoice('unit', index, 0))


def domestic_plans(survey: Survey, wars: frozenset[int], *, recovery: bool = False) -> list[Plan]:
    game, owner = survey.game, survey.owner
    rules, player = game.scenario.rules, game.players[owner]
    corruption = corruption_levels(game, owner=owner)
    focus = [city for city in sorted(survey.own, key=lambda city: (not city.capital, city.id)) if not city.disorder][:4]
    if not focus:
        return []
    hydro = Hydrology.from_world(game.world)
    network = TradeNetwork(game, owner=owner)
    shields = {city.id: city_production(game, city, corruption[city.id], hydro).useful for city in focus}
    city = max(focus, key=lambda town: (shields[town.id], town.size, town.capital))
    unit_options = [i for i, unit in enumerate(rules.units) if unit.domain == UnitDomain.LAND
                    and can_train(game, city, i, network=network)]
    guards = [i for i in unit_options if rules.units[i].defense > 0 and not rules.units[i].orders & UnitOrder.BUILD_CITY]
    mobiles = [i for i in guards if rules.units[i].movement > 0 and not rules.units[i].abilities & UnitAbility.IMMOBILE]
    defender = max(guards, key=lambda i: (rules.units[i].defense / max(1, city_unit_cost(game, city, rules.units[i])),
                                          rules.units[i].movement > 0), default=None)
    escort = max(mobiles, key=lambda i: (rules.units[i].defense / max(1, city_unit_cost(game, city, rules.units[i])),
                                           rules.units[i].movement), default=None)
    commerce = player_commerce(game, player, science_rate=0, hydro=hydro)
    net = commerce.net_gold - loan_payment_due(game, owner) - (commerce.wealth if recovery else 0)
    government = rules.governments[player.government]
    reserve = max(10, (max(0, government.unit_cost) * 2 - min(net, 5)) * 6) if government.free_units != -1 else 10
    plans = []
    has_garrison = not recovery or any(unit.owner == owner and point(unit) == point(city) and unit.escorting is None
                                       and can_defend_on_land(game, unit) for unit in game.units)
    if recovery and not has_garrison and defender is not None and not wars:
        plans.append(Plan('secure the garrison', (unit_step(city, defender),)))
    if wars and defender is not None:
        plans.append(Plan('reinforce the home front', (Step('deploy', defensive=True), unit_step(city, defender))))
        attackers = [i for i in unit_options if rules.units[i].attack > 0 and rules.units[i].movement > 0
                     and not rules.units[i].abilities & UnitAbility.IMMOBILE]
        visible = [town for town in survey.cities if town.owner in wars]
        if attackers and visible and (not recovery or (has_garrison and player.gold >= reserve and net >= 0)):
            routes = survey.routes(point(city))
            nearest = min(visible, key=lambda town: routes.get(point(town), 100))
            attacker = max(attackers, key=lambda i: rules.units[i].attack / max(1, city_unit_cost(game, city, rules.units[i])))
            plans.append(Plan('press a local front', (unit_step(city, attacker), Step('deploy', target=nearest.owner))))
    if player.gold < reserve and net > 0:
        plans.append(Plan('rebuild the treasury', (Step('reserve', gold=reserve),)))
    if not wars or len(survey.own) == 1:
        plans.extend(expansion_plans(survey, city, unit_options, defender, escort, reserve, recovery=recovery))
    research = available_technologies(game, player) if game.scenario.world_size is not None else []
    if recovery and player.researching is not None and player.beakers > 0:
        research = [technology for technology in research if technology == player.researching]
    economic = [i for i, building in enumerate(rules.buildings) if building.cost > 0 and not building.is_wealth_placeholder
                and not (building.population_cost or building.effects & (BuildingEffect.WONDER | BuildingEffect.SMALL_WONDER
                                                                         | BuildingEffect.CENTER_OF_EMPIRE))
                and (building.content_faces or building.commerce_bonus or building.research_bonus or building.effects & (
                     BuildingEffect.DOUBLES_CITY_GROWTH_RATE | BuildingEffect.PLUS50_PERCENT_COMMERCE
                     | BuildingEffect.PLUS50_PERCENT_RESEARCH | BuildingEffect.ALLOWS_CITY_SIZE2 | BuildingEffect.ALLOWS_CITY_SIZE3))]
    def value(index: int) -> float:
        kind = rules.buildings[index]
        growth = kind.effects & (BuildingEffect.DOUBLES_CITY_GROWTH_RATE | BuildingEffect.ALLOWS_CITY_SIZE2 | BuildingEffect.ALLOWS_CITY_SIZE3)
        return (3 + 4 * bool(growth) + kind.content_faces + 3 * bool(kind.commerce_bonus or kind.research_bonus)) / (
            max(1, city_building_cost(game, city, kind)) + 4 * max(0, kind.maintenance_cost))
    building = max((i for i in economic if can_build(game, city, i, network=network, hydro=hydro)), key=value, default=None)
    if building is not None:
        plans.append(Plan('improve city output', (Step('produce', city.id, ProductionChoice('building', building, 0)),)))
    unlock = max((i for i in economic if rules.buildings[i].required_advance in research), key=value, default=None)
    if research:
        if unlock is not None:
            tech = rules.buildings[unlock].required_advance
            choice = Step('produce', city.id, ProductionChoice('building', unlock, 0))
            flow = grounded(set(), {'improved'}, [('study', set(), 'knowledge', Step('research', technology=tech)),
                                                  ('build', {'knowledge'}, 'improved', choice)])
            plans.extend(Plan('research an economic improvement', steps) for steps in flow)
        elif player.researching is None or player.beakers == 0:
            plans.append(Plan('research the next advance', (Step('research', technology=research[0]),)))
    if not recovery and not wars and defender is not None and len(plans) <= 5:
        plans.append(Plan('reinforce before a crisis', (unit_step(city, defender),)))
    return plans[:7]


def expansion_plans(survey: Survey, city: City, options: list[int], defender: int | None,
                    escort: int | None, reserve: int, *, recovery: bool = False) -> list[Plan]:
    game, owner = survey.game, survey.owner
    rules = game.scenario.rules
    candidates = survey.destinations(city, reserved=reserved_settlements(game, owner))
    if not candidates or escort is None:
        return []
    available = [i for i in options if rules.units[i].orders & UnitOrder.BUILD_CITY]
    settlers = [unit for unit in game.units if unit.owner == owner and rules.units[unit.prototype].orders & UnitOrder.BUILD_CITY
                and unit.transported_by is None]
    local = [unit for unit in game.units if unit.owner == owner and point(unit) == point(city)]
    if any(unit.settler_mission is not None and unit.settler_mission.escort is not None for unit in settlers):
        return []  # An existing expedition is already on its way.
    if settlers and not any(unit in local for unit in settlers):
        return []
    facts = {'site known'}
    if any(unit in local for unit in settlers):
        facts.add('settler')
    guards = [unit for unit in local if can_defend_on_land(game, unit) and unit.escorting is None]
    if guards:
        facts.add('garrison')
    if len(guards) >= 2 and any(can_escort_settler(game, unit) for unit in guards):
        facts.add('escort')
    actions = []
    if not guards and defender is not None:
        actions.append(('train a garrison', set(), 'garrison', unit_step(city, defender)))
    hydro = Hydrology.from_world(game.world)
    growth = forecast_growth(game, city, city_food(game, city, hydro), hydro).turns
    if available:
        settler = min(available, key=lambda index: (city.size <= rules.units[index].population_cost,
                                                     city_unit_cost(game, city, rules.units[index])))
        if city.size > rules.units[settler].population_cost or growth is not None:
            needs = {'garrison', 'escort'} if recovery else {'garrison'}
            actions.append(('train a settler', needs, 'settler', unit_step(city, settler)))
    actions.append(('train an escort', {'garrison'}, 'escort', unit_step(city, escort)))
    result = []
    for destination in candidates[:2]:
        draft = [*actions, ('found the colony', {'site known', 'settler', 'escort', 'garrison'}, 'colony',
                            Step('settle', destination=destination))]
        for steps in grounded(facts, {'colony'}, draft):
            result.append(Plan('found a supported colony', steps, city.id, destination))
    if result and game.players[owner].gold < reserve:
        leading = result[0]
        wealth = city.id if city.shields_stored < 3 and rules.global_rules[0].wealth is not WealthRule.UNAVAILABLE else None
        result.insert(1, Plan('fund a colony before departure', (Step('reserve', wealth, gold=reserve), *leading.steps),
                              leading.origin, leading.destination))
    return result[:4]


def diplomatic_plans(wars: frozenset[int], offers: Iterable[StrategicOffer]) -> list[Plan]:
    plans, seen = [], set()
    for offer in sorted(offers, key=lambda option: -option.score):
        key = (offer.kind, offer.partner if offer.kind == 'war' else None,
               ('city' if offer.treaty.city else 'gold' if offer.treaty.gold else 'white') if offer.kind == 'peace' else None)
        if key in seen:
            continue
        seen.add(key)
        negotiate = Step('negotiate', offer=offer)
        actions = [('negotiate', set(), 'agreement', negotiate)]
        goal = {'agreement'}
        if offer.kind in ('war', 'joint_war'):
            target = offer.war if offer.war is not None else offer.target
            actions.append(('deploy', {'agreement'}, 'campaign', Step('deploy', target=target)))
            goal = {'campaign'}
        if offer.kind == 'peace' and len(wars) > 1:
            actions.append(('defend the remaining front', {'agreement'}, 'secure', Step('deploy', defensive=True)))
            goal = {'secure'}
        plans.extend(Plan(offer.kind.replace('_', ' '), path) for path in grounded(set(), goal, actions))
        if len(plans) >= 5:
            break
    return plans


def estimated_duration(game: GameState, owner: int, plan: Plan, outputs: dict[int, int], science: int) -> int:
    cities = {city.id: city for city in game.cities if city.owner == owner}
    rules = game.scenario.rules
    player = game.players[owner]
    spent = 0
    for step in plan.steps:
        if step.kind == 'produce' and step.city in cities and step.choice is not None:
            city = cities[step.city]
            if step.choice.kind == 'unit':
                cost = city_unit_cost(game, city, rules.units[step.choice.index])
            else:
                cost = city_building_cost(game, city, rules.buildings[step.choice.index])
            remaining = max(1, cost - (city.shields_stored if spent == 0 else 0))
            spent += (remaining + outputs[city.id] - 1) // outputs[city.id]
        elif step.kind == 'research' and game.scenario.world_size is not None:
            spent += min(rules.global_rules[0].maximum_research_time,
                         remaining_research_cost(game, player, step.technology) // science)
        else:
            spent += {'reserve': 8, 'settle': 9, 'deploy': 6, 'negotiate': 2}.get(step.kind, 0)
    return spent
