"""Match a funding loan with a shorter customer loan in the normal debt ledger."""

from dataclasses import dataclass

from .diplomacy import Loan
from .harbor_policy import policy_for
from .harbor_trade import HarborMarket, point
from .trade_calculator import CUSTOMER_TERM, FUNDING_TERM, CreditPrice, quote_credit


@dataclass(frozen=True)
class CreditDeal:
    merchant: int
    lender: int
    customer: int
    price: CreditPrice
    venue: int


@dataclass(frozen=True)
class MarketCredit:
    borrower: int
    lender: int
    venue: int
    principal: int
    repayment: int


def loan_markets(market: HarborMarket, borrower: int, lender: int) -> list[int]:
    if borrower == lender or lender not in market.book.merchants or not market.routes.can_deal(borrower, lender):
        return []
    return [v.id for v in sorted(market.markets.values(), key=lambda city: (-city.size, city.id))
            if v.owner == lender and any(market.routes.delivery(borrower, point(city), point(v)) is not None
                                         for city in market.city_lists.get(borrower, ()))]


def market_credit_options(market: HarborMarket, borrower: int, *, venue: int | None = None,
                          lender: int | None = None) -> list[MarketCredit]:
    game = market.game
    standing = game.diplomacy.standing(borrower)
    if standing < 50 or any(l.borrower == borrower for l in game.diplomacy.loans):
        return []
    terms = []
    operators = [lender] if lender is not None else sorted(market.book.merchants)
    for operator in operators:
        if lender is None and game.is_human_controlled(game.players[operator]):
            continue
        rate = 25 + (100 - standing) // 2
        affordable = 100 * (max(0, market.income(borrower)) // 2) * CUSTOMER_TERM // (100 + rate)
        principal = min(60, affordable, market.cash(operator) - 12)
        if principal < 8:
            continue
        for place in loan_markets(market, borrower, operator):
            if venue is None or venue == place:
                terms.append(MarketCredit(borrower, operator, place, principal,
                                          principal + (principal * rate + 99) // 100))
    return terms


def draw_market_credit(market: HarborMarket, deal: MarketCredit, *, issued_by: int | None = None) -> None:
    if deal not in market_credit_options(market, deal.borrower, venue=deal.venue, lender=issued_by):
        raise ValueError('That local credit offer has changed.')
    game = market.game
    market.begin_trading(deal.venue)
    game.players[deal.lender].gold -= deal.principal
    market.book.lend(deal.borrower, deal.venue, deal.principal)
    game.diplomacy.loans.append(Loan(deal.borrower, deal.lender, deal.repayment, CUSTOMER_TERM, game.turn + 1, deal.venue))
    market.invalidate_finance()
    market.book.record(game.turn, {deal.borrower, deal.lender},
                       f'Borrowed {deal.principal} gold for trading at {market.markets[deal.venue].name}.')


def credit_options(market: HarborMarket, merchant: int) -> list[CreditDeal]:
    game = market.game
    book = market.book
    borrowers = {loan.borrower for loan in game.diplomacy.loans}
    if (merchant not in book.merchants or merchant in borrowers
            or not any(city.owner == merchant for city in market.markets.values())):
        return []
    customers = [owner for owner in market.city_lists
                 if owner != merchant and not game.is_human_controlled(game.players[owner])
                 and not game.players[owner].defeated and market.routes.can_deal(merchant, owner)
                 and game.diplomacy.standing(owner) >= 50]
    quotes = []
    appetite = policy_for(game, merchant).credit
    for customer in customers:
        if customer in borrowers:
            continue
        venues = loan_markets(market, customer, merchant)
        if not venues:
            continue
        venue = max(venues, key=lambda city: (sum(o.owner == customer and o.market == city for o in book.listings),
                                              -book.available(customer, city), -venues.index(city)))
        customer_income = market.income(customer)
        reputation = game.diplomacy.standing(customer)
        customer_rate = 28 + (100 - reputation) // 2
        wanted = 36 + 8 * len(market.city_lists[customer]) - book.available(customer, venue)
        for lender in customers:
            if lender == customer or lender in book.merchants:
                continue
            treasury = game.players[lender].gold
            funding_rate = 12 if treasury >= 75 else 16
            available = market.cash(lender) - 16
            affordable = 100 * (max(0, customer_income) // 2) * CUSTOMER_TERM // (100 + customer_rate)
            # Larger orders expose more of the funding lender's cash. A
            # poor-standing customer also reduces the merchant's credit limit.
            business_limit = ((22 + 12 * len(market.city_lists[merchant])) * appetite
                              * (50 + reputation // 2) // 10_000)
            principal = min(wanted, available, affordable, business_limit)
            quote = quote_credit(principal, funding_rate, customer_rate, customer_income, reputation)
            if quote is not None and (market.cash(merchant) + max(0, market.income(merchant)) * FUNDING_TERM
                                      >= quote.funding_repayment + (quote.funding_repayment + FUNDING_TERM - 1) // FUNDING_TERM):
                quotes.append(CreditDeal(merchant, lender, customer, quote, venue))
    def expected_margin(deal: CreditDeal) -> int:
        price = deal.price
        risk = (100 - game.diplomacy.standing(deal.customer)) * price.principal // max(1, 3 * appetite)
        return price.margin - risk

    return sorted(quotes, key=lambda deal: (-expected_margin(deal), -deal.price.margin, deal.customer, deal.lender))


def fund_credit(market: HarborMarket, deal: CreditDeal) -> None:
    game = market.game
    merchant, lender, customer = deal.merchant, deal.lender, deal.customer
    quote = deal.price
    funding = Loan(merchant, lender, quote.funding_repayment, FUNDING_TERM, game.turn + 2)
    onward = Loan(customer, merchant, quote.customer_repayment, CUSTOMER_TERM, game.turn + 1, deal.venue)
    if game.players[lender].gold < quote.principal:
        raise ValueError('The funding lender no longer has the quoted principal.')
    if any(loan.borrower in (merchant, customer) for loan in game.diplomacy.loans):
        raise ValueError('The merchant or customer already has an outstanding loan.')
    if lender in market.book.merchants or deal.venue not in loan_markets(market, customer, merchant):
        raise ValueError('The funding loan cannot be routed to this trading account.')
    # Pass the principal straight to the customer's restricted trading account.
    market.begin_trading(deal.venue)
    game.players[lender].gold -= quote.principal
    market.book.lend(customer, deal.venue, quote.principal)
    game.diplomacy.loans.extend((funding, onward))
    market.invalidate_finance()
    name = game.scenario.civilizations[customer].name
    market.book.record(game.turn, {merchant, lender, customer},
                       f'Financed {name} at {market.markets[deal.venue].name} for {quote.principal} gold. '
                       f'Contracted interest margin {quote.margin}.')
