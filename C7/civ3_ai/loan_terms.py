"""Economy-scaled loan offers and their fiscal checks."""
from collections import Counter
from collections.abc import Iterator
from dataclasses import replace

from openciv3.extended_deals import ExtendedDeal

from .diplomacy_planner import Briefing
from .peace_terms import cash_above_reserve, treaty_price_unit

MINIMUM_AI_PRINCIPAL = 40
INSTALLMENTS = 12
EXTENDED_INSTALLMENTS = 24
OPENING_FEE_PERCENT = 20


def loan_price_unit(brief: Briefing) -> int:
    return max(2 * MINIMUM_AI_PRINCIPAL, treaty_price_unit(brief))


def lending_limit(brief: Briefing) -> int:
    cash = brief.game.players[brief.owner].gold
    return min(brief.spendable_treasury, cash_above_reserve(cash, loan_price_unit(brief)))


def installment(loan: ExtendedDeal) -> int:
    return (loan.repayment + loan.duration - 1) // loan.duration


def affordable_loan(brief: Briefing, loan: ExtendedDeal) -> ExtendedDeal | None:
    """Use the shortest term that leaves half of net income available."""
    headroom = max(0, brief.net_gold // 2)
    for duration in (INSTALLMENTS, EXTENDED_INSTALLMENTS):
        if loan.repayment <= headroom * duration:
            return replace(loan, duration=duration)
    return None


def with_loan_fee(loan: ExtendedDeal, fee_percent: int) -> ExtendedDeal:
    repayment = loan.gold + (loan.gold * fee_percent + 99) // 100
    return replace(loan, repayment=max(loan.repayment, repayment))


def lender_quote(brief: Briefing, request: ExtendedDeal) -> ExtendedDeal | None:
    """Decline when reserves are too small, or quote the lender's fee."""
    surplus = lending_limit(brief) - request.gold
    if surplus < 0:
        return None
    unit = loan_price_unit(brief)
    fee = 55 if surplus >= 2 * unit else 35 if surplus >= unit // 2 else OPENING_FEE_PERCENT
    return with_loan_fee(request, fee)


def loan_proposal_prior(brief: Briefing, deal: ExtendedDeal) -> float:
    fee_percent = 100 * (deal.repayment - deal.gold) / deal.gold
    return (56 + 26 * deal.gold / loan_price_unit(brief) - fee_percent / 3.5
            - (deal.duration - INSTALLMENTS) / 4)


def loan_offers(brief: Briefing, lender: int) -> Iterator[tuple[ExtendedDeal, float]]:
    """Request a larger buffer and offer smaller alternatives if needed."""
    game, borrower = brief.game, brief.owner
    unit = loan_price_unit(brief)
    shortfall = unit + (unit + 1) // 2 - game.players[borrower].gold
    if shortfall < MINIMUM_AI_PRINCIPAL or any(loan.borrower == borrower for loan in game.diplomacy.loans):
        return
    repay_budget = EXTENDED_INSTALLMENTS * max(0, brief.net_gold // 2)
    maximum = min(shortfall, repay_budget * 100 // (100 + OPENING_FEE_PERCENT))
    if maximum < MINIMUM_AI_PRINCIPAL:
        return
    for principal in sorted({min(unit // 2, maximum), min(unit, maximum), maximum}):
        opening = with_loan_fee(ExtendedDeal("loan", borrower, lender, principal), OPENING_FEE_PERCENT)
        deal = affordable_loan(brief, opening)
        if deal is not None:
            yield deal, loan_proposal_prior(brief, deal)


def price_loan_request(borrower: Briefing, request: ExtendedDeal, responding: dict[int, Briefing],
                       events: Counter[str]) -> ExtendedDeal | None:
    """Price a generated request before either side commits."""
    events["loan_candidate_requests"] += 1
    events["loan_requested_gold"] += request.gold
    events["loan_large_requests"] += request.gold >= 80
    lender = request.recipient
    if borrower.game.players[lender].gold < request.gold:
        return None
    if lender not in responding:
        responding[lender] = Briefing(borrower.game, lender)
    quote = lender_quote(responding[lender], request)
    if quote is None:
        return None
    if quote.repayment > request.repayment:
        events["loan_counteroffers"] += 1
    return affordable_loan(borrower, quote)


def loan_features(brief: Briefing, deal: ExtendedDeal, proposing: bool) -> tuple[float, float]:
    """Value repayment room and the interest in units of local output."""
    unit = loan_price_unit(brief)
    if proposing:
        estimate = brief.net_gold
    else:
        # The lender estimates income from settlements it knows and the sizes
        # of those it can see. It does not use the borrower's private ledger.
        visible = {(tile.x, tile.y) for tile in brief.visible_centers.get(deal.requester, ())}
        estimate = 3 * len(brief.centers.get(deal.requester, ()))
        estimate += sum(max(0, city.size - 3) for city in brief.game.cities
                        if city.owner == deal.requester and (city.x, city.y) in visible)
    margin = (estimate - installment(deal)) / (unit / 5)
    interest = (deal.repayment - deal.gold) / (3 * unit / 10)
    return margin, interest


def loan_response_prior(brief: Briefing, deal: ExtendedDeal) -> float:
    standing = brief.game.diplomacy.standing(deal.requester) - 65
    interest = 80 * (deal.repayment - deal.gold) / loan_price_unit(brief)
    return 40 + standing / 2 + interest


def record_loan(events: Counter[str], deal: ExtendedDeal) -> None:
    events["loans_with_principal_records"] += 1
    events["loan_principal_gold"] += deal.gold
    events["credit_market_signed_loans"] += 1
    events["credit_market_principal_gold"] += deal.gold
    events["credit_market_fee_gold"] += deal.repayment - deal.gold
    events["credit_market_higher_fee_signed"] += deal.repayment > deal.gold + (deal.gold * OPENING_FEE_PERCENT + 99) // 100
    if deal.gold >= 160:
        events["loans_principal_160_or_more"] += 1
    elif deal.gold >= 80:
        events["loans_principal_80_to_159"] += 1
    else:
        events["loans_principal_under_80"] += 1
