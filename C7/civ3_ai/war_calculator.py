"""Build and run standalone war and peace comparisons through the Rust calculator."""
from dataclasses import dataclass
from itertools import chain
import json
import os
import subprocess
from typing import Any

from openciv3.extended_deals import ExtendedDeal
from openciv3.game_state import GameState
from openciv3.trading import TradeDeal
from strategy.grid_geometry import distance

from .campaign_projection import CampaignProjection, Survey, point, project_campaign
from .forecast_workers import forecast_workers

PROTOCOL_VERSION = "2"


def _project_peace_trade(model: CampaignProjection, deal: TradeDeal, duration: int) -> dict[str, Any] | None:
    if deal.right_of_passage or deal.embargo_target is not None or deal.gives.resources or deal.receives.resources:
        return None
    if any(tech not in model.technologies for tech in (*deal.gives.technologies, *deal.receives.technologies)):
        return None
    scenario = model.request['scenario']
    campaign = scenario['campaign']
    campaign['market'] = {'duration': duration, 'attempt_percent': 0, 'ai_technology_trade': False}
    proposer, recipient = model.players[deal.proposer], model.players[deal.recipient]
    trade: dict[str, Any] = {'proposer': proposer, 'recipient': recipient, 'peace': True}
    for label, giver, receiver, side in (('gives', proposer, recipient, deal.gives),
                                          ('receives', recipient, proposer, deal.receives)):
        techs = [model.technologies[tech] for tech in side.technologies]
        # The negotiating table discloses these terms even if the rest of the treasury and technologies are unknown.
        projected = scenario['civilizations'][giver]
        projected['gold'] = max(projected['gold'], side.gold)
        giver_techs = set(campaign['players'][giver]['known_technologies'])
        receiver_techs = set(campaign['players'][receiver]['known_technologies'])
        campaign['players'][giver]['known_technologies'] = sorted(giver_techs.union(techs))
        campaign['players'][receiver]['known_technologies'] = sorted(receiver_techs.difference(techs))
        trade[label] = {'gold': side.gold, 'gold_per_turn': side.gold_per_turn, 'technologies': techs}
    return trade


def war_forecast_input(game: GameState, owner: int, rival: int,
                       peace: ExtendedDeal | TradeDeal | None) -> dict[str, Any] | None:
    if isinstance(peace, ExtendedDeal) and (peace.kind != 'peace' or {peace.requester, peace.recipient} != {owner, rival}):
        raise ValueError('The settlement must be a peace offer between the two civilizations')
    if isinstance(peace, TradeDeal) and (not (peace.gives.peace and peace.receives.peace)
                                       or {peace.proposer, peace.recipient} != {owner, rival}):
        raise ValueError('The trade must include peace between the two civilizations')
    survey = Survey(game, owner, route_limit=32)
    if not survey.own:
        return None
    homes = [(city, game.world.tile_at(*point(city))) for city in survey.own]
    rival_claims = {city.id for city in game.cities if city.owner == rival}
    front = []
    for location in survey.knowledge.visible:
        if game.ownership.get(location) not in rival_claims or (tile := survey.land(location)) is None:
            continue
        for home, origin in homes:
            if origin is not None and origin.continent == tile.continent:
                front.append((distance(game.world, origin, tile), home.id, location))
    border = min(front, default=None)
    opponents = []
    for city in survey.cities:
        if city.owner != rival:
            continue
        tile = game.world.tile_at(*point(city))
        if tile is None:
            continue
        for home, origin in homes:
            if origin is not None and origin.continent == tile.continent:
                opponents.append((distance(game.world, origin, tile), home.id, city.id))
    opponents.sort()
    priority = list(dict.fromkeys(city for _, _, city in opponents))[:4]
    near = min((pair for pair in (border[:2] if border is not None else None,
                                 opponents[0][:2] if opponents else None) if pair is not None), default=None)
    if near is not None:
        priority.append(near[1])
    if isinstance(peace, ExtendedDeal) and peace.city:
        priority.append(abs(peace.city) - 1)
    frontier = border[2] if border is not None else None
    model = project_campaign(survey, () if frontier is None else (frontier,), (rival,), priority,
                             include_fortification=True)
    if rival not in model.players:
        return None
    partner = model.players[rival]
    offer: dict[str, Any] = {'kind': 'war', 'partner': partner}
    trade = None
    duration = game.scenario.rules.deal_duration
    if peace is not None:
        incoming = peace.recipient == owner
        offer.update(kind='peace', incoming=incoming, duration=duration)
    if isinstance(peace, TradeDeal):
        trade = _project_peace_trade(model, peace, duration)
        if trade is None:
            return None
    elif isinstance(peace, ExtendedDeal):
        offer['gold'] = peace.gold
        if peace.city:
            cession = model.towns.get(abs(peace.city) - 1)
            if cession is None:
                return None
            offer['city'] = (cession + 1) * (1 if peace.city > 0 else -1)
        # An offer discloses a lower bound for the cash it promises.
        projected = model.request['scenario']['civilizations'][partner]
        projected['gold'] = max(projected['gold'], peace.gold if peace.recipient == owner else -peace.gold)
    position = {**model.request, 'turns': 24, 'seed': (game.seed ^ (game.turn << 11) ^ owner) % (1 << 64)}
    site = model.sites.get(frontier) if frontier is not None else None
    return {'war_forecast': {'position': position, 'offer': offer, 'frontier': site, 'trade': trade}}


@dataclass(frozen=True)
class WarCalculator:
    """Compare one proposed action on a projected campaign position."""

    executable: str

    @classmethod
    def discover(cls) -> 'WarCalculator | None':
        configured = os.environ.get('OPENCIV3_WAR_FORECASTS') or '1'
        if configured == '0':
            return None
        candidates = forecast_workers(configured, 'war_calculator')
        if configured == '1':
            candidates = chain(candidates, forecast_workers(configured, 'campaign_plan'))
        for executable in candidates:
            try:
                probe = subprocess.run([executable, '--war-forecast-protocol'], input='', encoding='utf-8',
                                       capture_output=True, timeout=1.2)
            except (OSError, subprocess.SubprocessError):
                continue
            if probe.returncode == 0 and probe.stdout.strip() == PROTOCOL_VERSION:
                return cls(executable)
        return None

    def run(self, request: dict[str, Any]) -> dict[str, Any]:
        completed = subprocess.run([self.executable], input=json.dumps(request), encoding='utf-8',
                                   capture_output=True, check=True, timeout=1.2)
        result = json.loads(completed.stdout)
        if (not isinstance(result, dict) or 'recommend' not in result
                or type(result['recommend']) not in (bool, type(None))
                or type(result.get('turns')) is not int
                or result.get('front') not in ('cities', 'frontier', 'unmapped')
                or not isinstance(result.get('samples'), list)
                or (result['recommend'] is not None and not result['samples'])):
            raise ValueError('The Rust worker returned an incomplete war forecast')
        return result
