"""Player-facing market quotes for the console host and Godot."""


from collections.abc import Mapping

from openciv3.cities import City
from openciv3.corruption import corruption_levels
from openciv3.harbor_credit import CreditDeal, MarketCredit, credit_options, draw_market_credit, fund_credit, market_credit_options
from openciv3.harbor_trade import HarborMarket
from openciv3.harbor_trade_state import MarketAccount
from openciv3.harbor_warehouse import Procurement, buy_stock, procure_options
from openciv3.trade_calculator import CUSTOMER_TERM, FUNDING_TERM, gold_rate, market_handling

from .session import ConsoleSession
from .harbor_quotes import _editable, _name, _token
from .harbor_shop import storefront


PAGES = ('shop', 'credit', 'ledger', 'markets', 'orders', 'advice', 'warehouse')
_LEGACY = ('resources', 'food', 'sell', 'resell')


def _credit_row(market: HarborMarket, quote: CreditDeal) -> dict[str, object]:
    price = quote.price
    customer, lender = _name(market, quote.customer), _name(market, quote.lender)
    t = market.game.turn
    first_in = (price.customer_repayment + CUSTOMER_TERM - 1) // CUSTOMER_TERM
    first_out = (price.funding_repayment + FUNDING_TERM - 1) // FUNDING_TERM
    return {
        'id': _token(quote),
        'label': f'+{price.margin} gold if repaid  ·  Lend {price.principal} to {customer}  ·  Funded by {lender}',
        'details': f'Borrow {price.principal} from {lender} and credit {customer} at {market.markets[quote.venue].name}. '
                   'The principal can only buy goods at that market.\n'
                   f'{customer} owes {price.customer_repayment} over {CUSTOMER_TERM} turns. You owe {price.funding_repayment} over {FUNDING_TERM} turns.\n'
                   'Installments come from national treasuries. If the customer defaults, your funding debt remains due.',
        'breakdown': f'First customer payment · {first_in} gold on turn {t + 1}. Your first payment · {first_out} gold on turn {t + 2}. '
                     f'Customer standing · {market.game.diplomacy.standing(quote.customer)} / 100.',
        'action': 'Fund both loans',
    }


def _borrow_row(m: HarborMarket, quote: MarketCredit, owner: int) -> dict[str, object]:
    venue = m.markets[quote.venue].name
    if quote.lender == owner:
        borrower = _name(m, quote.borrower)
        return {'id': _token(quote), 'label': f'Lend {quote.principal} gold to {borrower} at {venue}',
                'details': f'Fund {borrower} from your treasury. The principal can only buy goods at {venue}. '
                           f'{borrower} repays {quote.repayment} over {CUSTOMER_TERM} turns.',
                'breakdown': f'First payment on turn {m.game.turn + 1}.',
                'action': 'Fund market loan'}
    return {'id': _token(quote), 'label': f'Borrow {quote.principal} gold at {venue}',
            'details': f'{_name(m, quote.lender)} credits your account at {venue}. '
                       f'You can spend it on goods there. Repay {quote.repayment} from your treasury over {CUSTOMER_TERM} turns.',
            'breakdown': f'First payment on turn {m.game.turn + 1}.',
            'action': 'Accept market loan'}


def _warehouse_rows(m: HarborMarket, owner: int, destination: int, venue: int,
                    accept: str) -> dict[str, object]:
    homes = sorted((city for city in m.markets.values() if city.owner == owner),
                   key=lambda city: (-m.venue_capacity(city), city.id)) if owner in m.book.merchants else []
    chosen_home = next((city for city in homes if city.id == destination),
                       next((city for city in homes if city.id == venue), homes[0] if homes else None))
    home_id = chosen_home.id if chosen_home is not None else -1

    def quotes() -> list[Procurement]:
        offers: dict[tuple[int, int | None, int], Procurement] = {}
        for quote in procure_options(m, owner, home_id):
            c = quote.shipment.cargo
            # One best delivered quote for each market and comparable lot.
            offers.setdefault((c.market, c.resource, c.quantity), quote)
        return list(offers.values())

    offers = quotes()
    notice = ''

    def good(resource: int | None, quantity: int) -> str:
        return f'{quantity} food' if resource is None else m.game.scenario.rules.resources[resource].name

    if accept:
        quote = next((q for q in offers if _token(q) == accept), None)
        if quote is None:
            raise ValueError('This wholesale quote is no longer available.')
        lot = buy_stock(m, owner, quote.shipment.cargo.destination, quote)
        notice = f'{good(lot.resource, lot.cargo.quantity)} stocked at {m.cities[lot.cargo.destination].name}.'
        offers = quotes()
    rows: list[dict[str, object]] = []
    for lot in m.book.warehouse:
        c = lot.cargo
        if c.buyer != owner or c.destination != home_id:
            continue
        home, origin = m.cities[c.destination].name, m.cities[c.market].name
        status = f'On lease to turn {lot.sold_until}' if lot.sold_until is not None else f'For sale through turn {lot.sell_by}'
        rows.append({'id': '', 'action': '', 'label': f'{good(lot.resource, c.quantity)} · {home} · {status}',
                     'group': good(lot.resource, c.quantity) if lot.resource is not None else 'Food',
                     'details': f'Bought for {lot.price.buyer_cost} gold at {origin}. '
                                'Foreign buyers can buy stocked goods from your market or match a standing order.'})
    for offer in offers:
        q = offer.shipment
        c, p = q.cargo, q.price
        source, home = m.markets[c.market].name, m.cities[c.destination].name
        funded = m.funded(q)
        rows.append({'id': _token(offer) if funded else '', 'action': 'Buy and stock' if funded else '',
                     'label': f'{good(c.resource, c.quantity)} · {source} → {home} · {p.buyer_cost} gold',
                     'group': good(c.resource, c.quantity) if c.resource is not None else 'Food',
                     'details': f'Pay from your account at {source}. {_name(m, c.seller)} receives {p.seller_gold} gold there. '
                                + ('Sell at this supplier’s market or arrange credit there to fund this order.' if not funded
                                   else f'The lot is available for resale at {home}.'),
                     'breakdown': f'{p.seller_price} asking price + {p.freight} freight to {home} '
                                  f'+ {p.buyer_commission} wholesale buyer commission.'})
    return {'rows': rows, 'notice': notice, 'warehouse_city': home_id,
            'sites': [dict(id=city.id, name=city.name) for city in homes]}


def _market_rows(market: HarborMarket, owner: int) -> list[dict[str, object]]:
    records = market.book.accounts
    corruption = market.corruption if market.markets else corruption_levels(market.game, owner=owner)
    rows: list[dict[str, object]] = []
    cities = market.city_lists.get(owner, ())
    def order(city: City) -> tuple[bool, int, str, int]:
        ledger = records.get((city.id, owner), MarketAccount())
        return (city.id not in market.markets, -ledger.foreign_fees - ledger.resale_margin - ledger.hosting_fees, city.name, city.id)

    for city in sorted(cities, key=order):
        record = records.get((city.id, owner), MarketAccount())
        has_market = city.id in market.markets
        port = (city.x, city.y) in market.routes.ports
        handling = market_handling(city.size)
        if has_market:
            improvement = (f'Handling falls to {handling - 1} at size {3 * (city.size // 3 + 1)}.'
                           if handling else 'This market has reached the minimum handling charge.')
            route = (f'Trading capacity {market.venue_capacity(city)}. Handling {handling} gold for foreign sellers. {improvement} '
                     f'Local corruption {round(100 * corruption.get(city.id, 0))}%.')
        else:
            link = ('A Marketplace here would also let this harbor order premium food.'
                    if port and market.routes.open_port(city) else
                    'Connect it by road or an open harbor to reach suppliers and buyers.')
            route = f'Build a Marketplace here to host shipments. At its current size, handling would be {handling} gold. {link}'
        revenue = record.foreign_fees + record.resale_margin + record.hosting_fees
        commission = sum(amount for (venue, operator, _), amount in market.book.commission_turns.items()
                         if (venue, operator) == (city.id, owner))
        state = ('Market + harbor' if has_market and port else 'Market · No harbor' if has_market
                 else 'Harbor · No market' if port else 'No market or harbor')
        if (city.x, city.y) in market.routes.trade_ports:
            state = 'Market + Trade Harbor' if has_market else 'Trade Harbor · No market'
            route += ' Sea freight and visiting-merchant imports cost less at this port.'
        place = f'{city.name} · Size {city.size} · {state}'
        results = (f'Foreign buyers paid {record.foreign_fees} gold in fees. Resale profit {record.resale_margin} gold. '
                   f'Own purchases saved {record.waived_fees} gold in waived fees. '
                   f'Open listings earned {record.hosting_fees} gold in local fees. '
                   f'Trade agreements earned {gold_rate(commission)} gold for your treasury.')
        volume = (f'Shipments cleared {record.shipments} · Foreign purchases {record.foreign_buyers} · '
                  f'Delivered value {record.delivered_gold} gold. '
                  f'Leases {record.leases} · Food delivered {record.food} · Brokered resales {record.resales}.')
        rows.append({'id': '', 'label': f'{place} · {revenue} local gold · {gold_rate(commission)} treasury gold',
                     'details': f'{results}\n{volume}\n{route}',
                     'desk': 'shop', 'city': city.id, 'venue': city.id if has_market else -1,
                     'action': 'Visit this market' if has_market else 'Find a market'})
    return rows


def exchange(session: ConsoleSession, page: str, selected: int = -1, accept: str = '', venue: int = -1,
             fields: Mapping[str, object] | None = None) -> dict[str, object]:
    game = session.game
    owner = game.human_player
    if game.harbor_trade is None:
        return {'enabled': False, 'error': 'This campaign uses the standard trade rules.'}
    if page not in PAGES + _LEGACY:
        raise ValueError('Choose a page of the Harbor Exchange.')
    request = fields or {}
    if request.get('order_action') and page != 'orders':
        raise ValueError('Open Market orders to place or cancel a listing.')
    if page == 'advice':
        from .harbor_advice import advice_history
        from .harbor_recommendations import refresh_purchase_advice
        if accept:
            raise ValueError('Trade advice has no quote to accept.')
        if _editable(session):
            refresh_purchase_advice(game)
        return advice_history(game, mark_read=request.get('mark_read') is True)
    market = HarborMarket(game)
    book = market.book
    if book.leases or book.vendor_leases or book.warehouse:
        market.refresh_leases()
    active = _editable(session)
    if accept and not active:
        raise ValueError('Clear market trades during your turn.')

    if page == 'orders':
        from .harbor_board import order_desk
        if accept:
            raise ValueError('Use the market order form to post or cancel.')
        return order_desk(market, owner, venue, active, request)
    rows: list[dict[str, object]] = []
    notice = ''
    pending = [order for order in book.orders if order.sponsor == owner]
    shop_data: dict[str, object] = {}
    warehouse_data: dict[str, object] = {}
    if page == 'shop' or page in _LEGACY:
        shop_data = storefront(market, owner, selected, venue, accept, active, page)
    elif page == 'markets':
        if accept:
            raise ValueError('This market report has no transaction to confirm.')
        rows = _market_rows(market, owner)
    elif page == 'warehouse':
        warehouse_data = _warehouse_rows(market, owner, selected, venue, accept)
    elif page == 'ledger':
        if accept:
            order = next((order for order in pending if _token(order) == accept), None)
            if order is None:
                raise ValueError('That food order has already cleared or been canceled.')
            book.orders.remove(order)
            pending.remove(order)
            notice = 'Food order canceled.'
        for order in pending:
            city = market.cities.get(order.cargo.destination)
            destination = city.name if city is not None else 'Former city'
            rows.append({'id': _token(order), 'label': f'{order.cargo.quantity} food · {destination} · Pending',
                         'details': f'Pending harvest · Buyer {_name(market, order.cargo.buyer)} pays at most {order.price_limit} gold. '
                                    f'The price limit is held in the buyer’s local account at {market.cities[order.cargo.market].name if order.cargo.market in market.cities else "the former market"} until clearing.',
                         'action': 'Cancel food order'})
        for contract in book.vendor_leases:
            lot = contract.order
            if owner not in (lot.seller, lot.market_owner) or lot.resource is None:
                continue
            city = market.cities.get(lot.market)
            where = city.name if city else 'Former market'
            rows.append({'id': '', 'label': f'{game.scenario.rules.resources[lot.resource].name} export · {where}',
                         'details': f'{_name(market, lot.seller)} leases one deposit to visiting merchants until turn {contract.expires}.',
                         'action': ''})
        for lease in book.leases:
            cargo = lease.cargo
            if owner not in (cargo.buyer, cargo.seller, cargo.market_owner) or cargo.resource is None:
                continue
            good = game.scenario.rules.resources[cargo.resource].name
            city = market.cities.get(cargo.destination)
            place = city.name if city is not None else 'Former city'
            rows.append({'id': '', 'label': f'{good} lease · {place}',
                         'details': f'{_name(market, cargo.seller)} supplies {_name(market, cargo.buyer)} · Expires on turn {lease.expires}',
                         'action': ''})
        for loan in game.diplomacy.loans:
            if owner == loan.borrower:
                relationship = f'You owe {_name(market, loan.lender)}'
            elif owner == loan.lender:
                relationship = f'{_name(market, loan.borrower)} owes you'
            else:
                continue
            loan_city = market.cities.get(loan.market) if loan.market is not None else None
            restriction = f' · Principal credited at {loan_city.name if loan_city else "a former market"}' if loan.market is not None else ''
            rows.append({'id': '', 'label': f'{relationship} {loan.remaining} gold',
                         'details': f'{loan.amount_due} treasury gold due on turn {loan.next_turn} · '
                                    f'{loan.installments} installments remaining{restriction}',
                         'action': ''})
        for agreement in book.food_agreements:
            cargo = agreement.cargo
            if owner in (cargo.buyer, cargo.seller, cargo.market_owner):
                city = market.cities.get(cargo.destination)
                rows.append({'id': '', 'action': '', 'label': f'{cargo.quantity} food per harvest · {city.name if city else "Former city"}',
                             'details': f'{agreement.price.buyer_cost} gold per delivered lot until turn {agreement.expires}. '
                                        'Deliveries need food, demand and trading gold at the same market.'})
        for entry in reversed(book.entries):
            if owner in entry.parties:
                rows.append({'id': '', 'label': entry.message, 'details': f'Cleared on turn {entry.turn}', 'action': ''})
    elif page == 'credit':
        loans = credit_options(market, owner)
        borrowers = market_credit_options(market, owner)
        borrowers.extend(offer for other in market.city_lists if other != owner
                         for offer in market_credit_options(market, other, lender=owner))
        if accept:
            deal = next((deal for deal in loans if _token(deal) == accept), None)
            borrowing = next((deal for deal in borrowers if _token(deal) == accept), None)
            if deal is not None:
                fund_credit(market, deal)
                notice = f'Both loans funded. The customer can spend the principal at {market.markets[deal.venue].name}.'
            elif borrowing is not None:
                draw_market_credit(market, borrowing, issued_by=owner if borrowing.lender == owner else None)
                trader = 'your' if borrowing.borrower == owner else f'{_name(market, borrowing.borrower)}’s'
                notice = (f'{borrowing.principal} gold credited to {trader} account '
                          f'at {market.markets[borrowing.venue].name}.')
            else:
                raise ValueError('Credit terms changed. Select a current quote.')
            loans, borrowers = [], []
        rows = [_credit_row(market, quote) for quote in loans] + [_borrow_row(market, quote, owner) for quote in borrowers]
    own_markets = sum(city.owner == owner for city in market.markets.values())
    ports = len(market.ports.get(owner, ()))
    merchant = owner in book.merchants
    status = '' if shop_data else _desk_help(market, owner, page, bool(rows))
    return {'enabled': True, 'editable': active, 'merchant': merchant, 'treasury': game.players[owner].gold,
            'sites': [], 'rows': rows,
            'pending': len(pending), 'market_receipts': book.receipts.get(owner, 0),
            'resale_margin': book.margins.get(owner, 0), 'markets': own_markets, 'harbors': ports,
            'status': status, 'notice': notice, **shop_data, **warehouse_data}


def _desk_help(market: HarborMarket, owner: int, page: str, has_rows: bool) -> str:
    game = market.game
    if page == 'markets':
        if not market.city_lists.get(owner):
            return 'Found a city to see where you could open a Marketplace.'
        since = market.book.accounts_since
        return ('Compare actual fee income, resale earnings and traffic under your government. '
                + (f'City accounts began on turn {since}. Earlier national totals remain unassigned.'
                   if since is not None else 'Choose a city to see how growth would change its handling charge.'))
    if page == 'ledger':
        return 'Review receipts, leases and loan due dates. Cancel pending food before the harvest.'
    if page == 'warehouse':
        return ('Buy stock from a foreign market using gold held there. Use Market orders to fill foreign bids.'
                if owner in market.book.merchants else 'Cross-market stocking requires a merchant charter.')
    if any(loan.borrower == owner and loan.market is None for loan in game.diplomacy.loans):
        return 'You already owe a funding loan. Check the Ledger for its balance and due date.'
    if has_rows:
        return 'Market loan principal stays at the lender’s market. Repay installments from national treasuries.'
    if owner not in market.book.merchants:
        return 'This desk requires a merchant charter. You can still buy, sell and earn fees at your markets.'
    if not any(c.owner == owner for c in market.markets.values()):
        return 'Build a Marketplace in one of your cities to operate the credit desk.'
    if any(loan.borrower == owner for loan in game.diplomacy.loans):
        return 'You already owe a funding loan. Check the Ledger for its remaining balance and repayment date.'
    if sum(market.routes.can_deal(owner, p) for p in market.city_lists if p != owner) < 2:
        return 'Meet two peaceful trading partners. One must have spare cash and the other must need credit.'
    return 'No loan pair qualifies today. A cash-rich lender and a solvent borrower with good standing must agree to terms.'
