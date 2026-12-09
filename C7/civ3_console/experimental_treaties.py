"""Reference-host commands for experimental agreements."""
from typing import Any

from civ3_ai.diplomacy_planner import Briefing
from civ3_ai.league_ai import LeagueCivilizationAI, TreatyOffer
from civ3_ai.leader_personality import leader_emotions
from civ3_ai.loan_terms import installment, lender_quote, loan_proposal_prior, with_loan_fee
from openciv3.diplomacy_actions import accepts_contact
from openciv3.extended_deals import ExtendedDeal, loan_venue, plan_city_cession, validate_extended_deal
from openciv3.recurring_deals import DealDirection, DealKind

from .session import ConsoleSession


LABELS = {'loan': 'Loan', 'peace': 'Peace Settlement', 'non_aggression': 'Non-Aggression Pact',
          'defense': 'Mutual Defense', 'passage': 'Right of Passage', 'joint_war': 'Joint Declaration of War'}


def _active_player(session: ConsoleSession) -> int:
    turn = session.controller.human_turn
    if not session.game.diplomacy.experimental or turn is None or turn.defeated:
        raise ValueError('Open experimental negotiations during your turn')
    return turn.owner


def _legal(session: ConsoleSession, offer: ExtendedDeal) -> bool:
    try:
        validate_extended_deal(session.game, offer)
    except ValueError:
        return False
    return True


def treaty_options(session: ConsoleSession, partner_name: str) -> dict[str, Any]:
    owner = _active_player(session)
    game = session.game
    names = game.scenario.civilizations
    other = next((index for index in game.players[owner].contacts if names[index].name == partner_name), None)
    if other is None or not accepts_contact(game, other, owner):
        raise ValueError('This civilization is unavailable for negotiations')
    at_war = game.diplomacy.at_war(owner, other)
    targets = [index for index in sorted(game.players[owner].contacts & game.players[other].contacts)
               if _legal(session, ExtendedDeal('joint_war', owner, other, opponent=index))]
    choices = (['peace'] if at_war else [kind for kind in ('non_aggression', 'defense', 'passage')
                                       if _legal(session, ExtendedDeal(kind, owner, other))])
    if not at_war and targets:
        choices.append('joint_war')
    if not at_war and _legal(session, ExtendedDeal('loan', owner, other, 1, repayment=1)):
        choices.append('loan')
    if not at_war and _legal(session, ExtendedDeal('loan', other, owner, 1, repayment=1)):
        choices.append('lend')
    cities = [[0, 'No city']]
    if at_war:
        for city in game.cities:
            if city.owner not in (owner, other):
                continue
            buyer = other if city.owner == owner else owner
            if plan_city_cession(game, city, buyer) is not None:
                sign = 1 if city.owner == owner else -1
                cities.append([sign * (city.id + 1), ('Cede ' if sign > 0 else 'Request ') + city.name])
    relationship = game.diplomacy.relationships.get((owner, other))
    treaties = {DealKind.NON_AGGRESSION: 'Non-Aggression Pact', DealKind.DEFENSIVE_PACT: 'Mutual Defense',
                DealKind.ACCESS_GRANT: 'Right of Passage', DealKind.MILITARY_ALLIANCE: 'Joint War'}
    active = []
    for deal in relationship.deals if relationship else ():
        if deal.kind not in treaties or not deal.is_active(game.turn):
            continue
        label = treaties[deal.kind]
        if deal.kind == DealKind.ACCESS_GRANT:
            inbound = deal.direction == DealDirection.INBOUND
            label = f'Right of Passage into {partner_name}' if inbound else f'Right of Passage for {partner_name}'
        active.append(f'{label} · {deal.turns_remaining(game.turn)} turns left')
    for loan in game.diplomacy.loans:
        if {loan.borrower, loan.lender} == {owner, other}:
            borrower = 'You owe' if loan.borrower == owner else f'{partner_name} owes'
            active.append(f'{borrower} {loan.remaining} gold · up to {loan.amount_due} per turn')
    attitude = ''
    ai = session.controller.ai
    if isinstance(ai, LeagueCivilizationAI) and other in ai.personalities:
        emotions = leader_emotions(Briefing(game, other), owner, ai.personality(game, other))
        if emotions.anger > 0.6 or any(rival == other for rival, _ in ai.hostility_toward_human(game)):
            attitude = 'Hostile'
        elif emotions.fear > 0.4 or emotions.trust < -0.2:
            attitude = 'Wary'
        elif emotions.trust > 0.28:
            attitude = 'Friendly'
        else:
            attitude = 'Reserved'
    return {'partner': other, 'name': partner_name, 'turn': game.turn,
            'standing': game.diplomacy.standing(other), 'your_standing': game.diplomacy.standing(owner),
            'attitude': attitude,
            'gold': game.players[owner].gold, 'partner_gold': game.players[other].gold,
            'kinds': [[kind, 'Offer a Loan' if kind == 'lend' else LABELS[kind]] for kind in choices],
            'cities': cities, 'targets': [[index, names[index].name] for index in targets], 'active': active}


def describe_treaty(session: ConsoleSession, offer: ExtendedDeal, *, city_name: str | None = None) -> str:
    game = session.game
    if offer.kind == 'loan':
        borrower = game.scenario.civilizations[offer.requester].name
        lender = game.scenario.civilizations[offer.recipient].name
        fee = offer.repayment - offer.gold
        try:
            venue = loan_venue(game, offer.requester, offer.recipient)
        except ValueError:
            return f'{lender} no longer has a reachable market for this loan.'
        city = next((c for c in game.cities if c.id == venue), None)
        deposit = f' The principal stays in {borrower}’s trading account at {city.name}.' if city else ''
        return (f'{borrower} borrows {offer.gold} gold from {lender}.{deposit}\n'
                f'{offer.repayment} gold total, including {fee} interest ({100 * fee / offer.gold:g}%).\n'
                f'Up to {installment(offer)} gold per turn for {offer.duration} turns.')
    if offer.kind == 'sponsor_war':
        assert offer.opponent is not None
        partner = game.scenario.civilizations[offer.recipient].name
        opponent = game.scenario.civilizations[offer.opponent].name
        description = f'{partner} declares war on {opponent}'
    elif offer.kind == 'passage':
        traveler = game.scenario.civilizations[offer.requester].name
        host = game.scenario.civilizations[offer.recipient].name
        description = f'{traveler} may enter territory held by {host}'
    else:
        description = LABELS[offer.kind]
        if offer.opponent is not None:
            description += f' against {game.scenario.civilizations[offer.opponent].name}'
    if offer.kind not in ('peace', 'sponsor_war'):
        description += f' for {offer.duration} turns'
    terms = [description]
    if offer.gold:
        payer = offer.requester if offer.gold > 0 else offer.recipient
        terms.append(f'{game.scenario.civilizations[payer].name} pays {abs(offer.gold)} gold.')
    if offer.city:
        city_id = abs(offer.city) - 1
        name = city_name or next((city.name for city in game.cities if city.id == city_id), f'City #{city_id}')
        owner = game.scenario.civilizations[offer.recipient if offer.city > 0 else offer.requester].name
        terms.append(f'{name} passes to {owner}.')
    return '\n'.join(terms)


def incoming_treaty(session: ConsoleSession) -> dict[str, Any] | None:
    pending = session.controller.ai.pending_trade
    if not isinstance(pending, TreatyOffer):
        return None
    return {'name': session.game.scenario.civilizations[pending.offer.proposer].name,
            'description': describe_treaty(session, pending.treaty)}


def _quote(session: ConsoleSession, request: dict[str, Any]) -> tuple[ExtendedDeal, bool]:
    owner = _active_player(session)
    game = session.game
    ai = session.controller.ai
    if not isinstance(ai, LeagueCivilizationAI):
        raise ValueError('Experimental AI is unavailable in this session')
    fields = ('partner', 'turn', 'gold', 'fee', 'duration', 'city', 'target')
    if any(type(request.get(field)) is not int for field in fields):
        raise ValueError('Enter whole numbers for the treaty terms')
    other, turn, gold, fee, duration, city, target = (request[field] for field in fields)
    if turn != game.turn or other not in game.players[owner].contacts or not 1 <= duration <= 100:
        raise ValueError('Refresh the treaty options for the current turn')
    kind = request.get('kind')
    if not isinstance(kind, str) or kind not in (*LABELS, 'lend'):
        raise ValueError('Choose an agreement')
    if kind in ('loan', 'lend'):
        if gold <= 0 or not 0 <= fee <= 100:
            raise ValueError('A loan needs a positive principal and interest from 0% to 100%')
        borrower, lender = (other, owner) if kind == 'lend' else (owner, other)
        deal = with_loan_fee(ExtendedDeal('loan', borrower, lender, gold, duration=duration), fee)
        validate_extended_deal(game, deal)
        if kind == 'lend':
            brief = Briefing(game, other)
            affordable = installment(deal) <= max(0, brief.net_gold // 2)
            gain = ai._deal_score(brief, deal, loan_proposal_prior(brief, deal), proposing=True) if affordable else 0
            return deal, gain > 0 and (ai.campaign_planner is None or ai.campaign_planner.assess_offer(game, other, deal, gain))
        priced = lender_quote(Briefing(game, other), deal)
        if priced is None:
            return deal, False
        deal = priced
    else:
        deal = ExtendedDeal(kind, owner, other, gold, duration=duration,
                            city=city if kind == 'peace' else 0, opponent=target if kind == 'joint_war' else None)
    validate_extended_deal(game, deal)
    return deal, ai.accepts_treaty(game, deal)


def quote_treaty(session: ConsoleSession, request: dict[str, Any]) -> dict[str, Any]:
    deal, accepted = _quote(session, request)
    return {'accepted': accepted, 'description': describe_treaty(session, deal), 'repayment': deal.repayment}


def sign_treaty(session: ConsoleSession, request: dict[str, Any]) -> str:
    deal, accepted = _quote(session, request)
    if not accepted:
        raise ValueError('The other civilization declined these terms')
    if request.get('quoted_repayment') != deal.repayment:
        raise ValueError('The quoted terms changed. Review the current quote before signing.')
    ai = session.controller.ai
    assert isinstance(ai, LeagueCivilizationAI)
    session.controller.game = ai._execute_treaty(session.game, deal, session.controller.rng)
    return f'Treaty signed\n{describe_treaty(session, deal)}'
