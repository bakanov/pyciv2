"""Show agreements and other world events from a fully AI-controlled game."""

import os

from civ3_ai.experimental_ai import enable_experimental_ai, ranked_roster
from civ3_ai.league_ai import LeagueCivilizationAI
from civ3_ai.league_policy import LeaguePolicy
from civ3_ai.policy_audit import LEARNED_POLICY_START_TURN, ROBUST_POLICY_NAME
from civ3_ai.war_forecasting import WarReview, war_forecaster_seats
from openciv3.extended_deals import ExtendedDeal
from openciv3.game_state import GameState
from openciv3.trading import TradeDeal

from . import native_api as api
from .experimental_treaties import describe_treaty
from .session import ConsoleSession
from .turn_notices import TurnNotice


def start_autopilot(session: ConsoleSession) -> str:
    if session.game.turn != 0:
        raise ValueError("Start a new game to use Autopilot Mode")
    if not isinstance(session.controller.ai, LeagueCivilizationAI):
        raise ValueError("Autopilot Mode requires Experimental AI")
    followed_policy = None
    if requested := os.environ.get("OPENCIV3_AUTOPILOT_POLICY"):
        learned = (entry.policy for entry in ranked_roster() if isinstance(entry.policy, LeaguePolicy))
        followed_policy = next((policy for policy in learned if str(policy.id) == requested), None)
        if followed_policy is None:
            raise ValueError(f"Unknown learned Autopilot policy {requested!r}")
    api.set_observer_mode(session, True, autopilot=True)
    enable_experimental_ai(session.controller, followed_policy=followed_policy)
    ai = session.controller.ai
    assert isinstance(ai, LeagueCivilizationAI)
    policy = ai.policies[session.game.human_player]
    return (f"Autopilot Mode opens with the {ROBUST_POLICY_NAME}. "
            f"The followed civilization switches to learned policy {policy.id} on turn {LEARNED_POLICY_START_TURN}.")


def stop_autopilot(session: ConsoleSession) -> None:
    ai = session.controller.ai
    if isinstance(ai, LeagueCivilizationAI):
        ai.observed_agreements.clear()
        owner = session.game.human_player
        ai.policies.pop(owner, None)
        ai.personalities.pop(owner, None)
        if ai.war_forecaster is not None:
            ai.war_forecaster.seats = war_forecaster_seats(session.game)
            ai.war_forecaster.reviews.pop(owner, None)


def policy_audit_notices(session: ConsoleSession, previous_turn: int) -> list[TurnNotice]:
    game, ai = session.game, session.controller.ai
    if not isinstance(ai, LeagueCivilizationAI) or ai.policy_audit is None:
        return []
    notices: list[TurnNotice] = []
    if previous_turn < LEARNED_POLICY_START_TURN <= game.turn and not game.game_over:
        notices.append(('world', f'Turn {LEARNED_POLICY_START_TURN} AI policy change. '
                        'AI civilizations now use their assigned policies.', 0, 0, None))
    if not ai.policy_audit.reports:
        return notices
    report = ai.policy_audit.reports[-1]
    if not previous_turn < report.turn <= game.turn:
        return notices
    viewer = game.human_player
    observed = game.players[viewer].contacts | {viewer}
    labels = game.scenario.civilizations
    assigned = ', '.join(labels[owner].name for owner in report.assigned if owner in observed)
    released = ', '.join(labels[owner].name for owner in report.released if owner in observed
                         and not game.players[owner].defeated)
    if assigned:
        notices.append(('world', f'Turn {report.turn} AI audit assigned the {ROBUST_POLICY_NAME} to {assigned}.', 0, 0, None))
    if released:
        notices.append(('world', f'Turn {report.turn} AI audit restored the assigned policy for {released}.', 0, 0, None))
    return notices


def _trade_terms(game: GameState, deal: TradeDeal) -> str:
    names = game.scenario.civilizations
    rules = game.scenario.rules
    terms: list[str] = []
    for owner, offer in ((deal.proposer, deal.gives), (deal.recipient, deal.receives)):
        items = [rules.technologies[index].name for index in offer.technologies]
        items.extend(rules.resources[index].name for index in offer.resources)
        if offer.gold:
            items.append(f"{offer.gold} gold")
        if offer.gold_per_turn:
            items.append(f"{offer.gold_per_turn} gold per turn")
        if items:
            terms.append(f"{names[owner].name} gives {', '.join(items)}")
    if deal.gives.resources or deal.receives.resources or deal.gives.gold_per_turn or deal.receives.gold_per_turn:
        terms.append(f"Recurring terms run for {rules.deal_duration} turns.")
    if deal.embargo_target is not None:
        terms.append(f"Trade embargo against {names[deal.embargo_target].name}")
    return "\n".join(terms)


def _agreement_notice(session: ConsoleSession, deal: TradeDeal | ExtendedDeal, city_name: str | None) -> TurnNotice:
    game = session.game
    names = game.scenario.civilizations
    if isinstance(deal, ExtendedDeal):
        proposer, recipient = deal.requester, deal.recipient
        terms = describe_treaty(session, deal, city_name=city_name)
    else:
        proposer, recipient = deal.proposer, deal.recipient
        terms = _trade_terms(game, deal)
    return "negotiation", f"{names[proposer].name} → {names[recipient].name}\n{terms}", 0, 0, None


def _war_forecast_notice(session: ConsoleSession, review: WarReview) -> TurnNotice:
    names = session.game.scenario.civilizations
    rival = names[review.rival].name
    offer = f'Make peace with {rival}' if review.peace is not None else f'Declare war on {rival}'
    lines = [f'{offer} on turn {review.turn}.']
    if isinstance(review.peace, ExtendedDeal) and (review.peace.gold or review.peace.city):
        lines.extend(describe_treaty(session, review.peace).splitlines()[1:])
    elif isinstance(review.peace, TradeDeal) and (terms := _trade_terms(session.game, review.peace)):
        lines.append(terms)
    result = review.result
    if result is None or result['recommend'] is None:
        lines.append('Inconclusive. The AI used its usual policy.')
    else:
        advice = 'Proceed' if result['recommend'] else 'Keep the current stance'
        lines.append(f'{result["turns"]}-turn forecast. {advice}.')
        if result['front'] == 'unmapped':
            lines.append('Land front unmapped. This comparison covers the terms and cost of continuing the war.')
        elif result['front'] == 'frontier':
            lines.append('Enemy reserves estimated from the visible frontier.')
        lines.append('Current stance → proposed action. Outcomes at the end of the run. Counts show our side / their side.')
        for sample in result['samples']:
            before, after = sample['hold'], sample['act']
            stance = ['At war' if outcome['at_war'] else 'No war' for outcome in (before, after)]
            lines.append(f'{sample["assumed_reserves"]} reserve units. {stance[0]} → {stance[1]}. '
                         f'Cities {before["cities"]}/{before["rival_cities"]} → {after["cities"]}/{after["rival_cities"]}. '
                         f'Losses {before["combat_losses"]}/{before["rival_combat_losses"]} → '
                         f'{after["combat_losses"]}/{after["rival_combat_losses"]}. '
                         f'Gold {before["treasury"]} → {after["treasury"]}.')
    return 'war_forecast', '\n'.join(lines), 0, 0, None


def autopilot_notices(session: ConsoleSession, previous_owners: dict[int, int]) -> list[TurnNotice]:
    game = session.game
    ai = session.controller.ai
    assert isinstance(ai, LeagueCivilizationAI)
    agreements = ai.observed_agreements
    notices = [_agreement_notice(session, deal, city_name) for deal, city_name in agreements]
    agreements.clear()
    if ai.war_forecaster is not None:
        notices.extend(_war_forecast_notice(session, review)
                       for review in ai.war_forecaster.reviews.pop(game.human_player, ()))
    names = game.scenario.civilizations
    founded = 0
    for city in game.cities:
        former = previous_owners.get(city.id)
        if former is None and city.owner == game.human_player:
            founded += 1
        elif former is not None and former != city.owner and game.human_player in (former, city.owner):
            message = f"{names[city.owner].name} takes control of {city.name} from {names[former].name}."
            notices.append(("world", message, 0, 0, (city.x, city.y)))
    if founded:
        message = "One city founded." if founded == 1 else f"{founded} cities founded."
        notices.append(("world", message, 0, 0, None))
    return notices
