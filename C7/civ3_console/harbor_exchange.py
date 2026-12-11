"""Player-facing market quotes for the console host and Godot."""


from collections.abc import Mapping

from openciv3.cities import City
from openciv3.corruption import corruption_levels
from openciv3.harbor_credit import CreditDeal, MarketCredit, credit_options, draw_market_credit, fund_credit, market_credit_options
from openciv3.harbor_recruitment import (
    MAX_ADVANCES_AHEAD, MIN_ADVANCES_AHEAD, hire_recruit, recruitment_quotes, recruitment_sites,
)
from openciv3.harbor_trade import HarborMarket
from openciv3.harbor_trade_state import MarketAccount
from openciv3.harbor_warehouse import Procurement, buy_stock, procure_options
from openciv3.trade_calculator import CUSTOMER_TERM, FUNDING_TERM, gold_rate, market_handling

from .session import ConsoleSession
from .harbor_quotes import _editable, _name, _token
from .harbor_shop import _venues, storefront


PAGES = ('shop', 'credit', 'ledger', 'markets', 'orders', 'advice', 'warehouse', 'recruitment')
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


def _recruitment_desk(market: HarborMarket, owner: int, selected: int, accept: str) -> dict[str, object]:
    sites = recruitment_sites(market, owner)
    if not sites:
        if accept:
            raise ValueError('Recruitment requires a merchant charter and an open harbor connected to your designated market.')
        guide = ('Recruiting from independent merchants requires a merchant charter.' if owner not in market.book.merchants
                 else 'Connect an open harbor to one of your designated markets to receive recruits.')
        return {'status': guide}
    site = next((site for site in sites if site.port == selected), sites[0])
    game = market.game
    rules = game.scenario.rules
    player = game.players[owner]
    port, venue = market.cities[site.port], market.markets[site.venue]
    quotes = recruitment_quotes(market, owner, site)
    notice = ''
    if accept:
        quote = next((quote for quote in quotes if selected == site.port and _token(quote) == accept), None)
        if quote is None:
            raise ValueError('This recruitment quote is no longer available. Select a current offer.')
        recruit = hire_recruit(market, quote)
        rank_name = rules.experience_levels[recruit.experience].name
        notice = f'Recruited {rank_name} {recruit.name} at {port.name} for {quote.price.total} treasury gold.'
        quotes = recruitment_quotes(market, owner, site)
    rows = []
    for quote in quotes:
        unit = rules.units[quote.prototype]
        rank = rules.experience_levels[quote.experience]
        technology = rules.technologies[unit.prerequisite]
        price = quote.price
        shortfall = max(0, price.total - player.gold)
        era = ' in the next era' if technology.era > player.era else ''
        home_civilization = unit.unique_civilization
        origin = game.scenario.civilizations[home_civilization].name if home_civilization is not None else ''
        rows.append({
            'id': _token(quote), 'label': f'{rank.name} {unit.name} · {price.total} gold · {quote.advances} advances ahead',
            'group': unit.name, 'icon': unit.icon,
            'details': (f'{origin}’s unique unit. ' if origin else '')
                       + f'Normally unlocked by {technology.name}{era}. '
                       f'Attack {unit.attack} · Defense {unit.defense} · Movement {unit.movement} · '
                       f'{rank.base_hit_points + unit.hp_bonus} HP'
                       + (f' · Bombard {unit.bombard_strength}' if unit.bombard_strength else '')
                       + (f'\nRequires {shortfall} more treasury gold.' if shortfall else ''),
            'breakdown': f'{price.training} training value + {price.premium} merchant premium + {price.rank} rank fee.',
            'action': '' if shortfall else 'Recruit unit',
            'prototype': quote.prototype, 'experience': quote.experience, 'price': price.total,
            'advances': quote.advances, 'technology': unit.prerequisite, 'origin': origin,
        })
    guide = (f'Pay treasury gold at {venue.name}. Recruits land at {port.name} and can move next turn.' if rows else
             f'No units have an unlock on a research path {MIN_ADVANCES_AHEAD}–{MAX_ADVANCES_AHEAD} advances long.')
    return {'rows': rows, 'sites': [dict(id=site.port, name=market.cities[site.port].name) for site in sites],
            'status': guide, 'notice': notice, 'recruitment_city': port.id}


def _designation_token(market: HarborMarket, city: City) -> str:
    return f'designate:{market.game.turn}:{city.id}'


def _deposit_terms(market: HarborMarket, owner: int) -> dict[str, tuple[City, int]]:
    if owner not in market.book.merchants or (treasury := market.game.players[owner].gold) <= 0:
        return {}
    amounts = sorted({gold for gold in (1, 5, 10, 25, 50, 100, treasury) if gold <= treasury})
    return {f'deposit:{market.game.turn}:{city.id}:{gold}:{treasury}': (city, gold)
            for city in _venues(market, owner) for gold in amounts}


def _deposit_row(token: str, market: HarborMarket, owner: int, city: City, gold: int) -> dict[str, object]:
    return {'id': token, 'label': f'Deposit {gold} gold at {city.name}', 'group': f'Deposits · {city.name}',
            'details': f'Transfer {gold} gold from your national treasury to your trading account at {city.name}. '
                       f'Your available balance there will be {market.book.available(owner, city.id) + gold} gold.',
            'action': 'Deposit treasury gold'}


def _market_rows(market: HarborMarket, owner: int) -> list[dict[str, object]]:
    records = market.book.accounts
    corruption = market.corruption if market.market_buildings else corruption_levels(market.game, owner=owner)
    rows: list[dict[str, object]] = []
    cities = market.city_lists.get(owner, ())
    def order(city: City) -> tuple[bool, int, str, int]:
        ledger = records.get((city.id, owner), MarketAccount())
        return (city.id not in market.markets, -ledger.foreign_fees - ledger.resale_margin - ledger.hosting_fees, city.name, city.id)

    for city in sorted(cities, key=order):
        record = records.get((city.id, owner), MarketAccount())
        has_market = city.id in market.market_buildings
        exchange_open = city.id in market.markets
        designation = market.designated_market(city.id)
        merchant = owner in market.book.merchants
        selectable = has_market and merchant and not exchange_open and (designation is None or not designation.locked)
        port = (city.x, city.y) in market.routes.ports
        handling = market_handling(city.size)
        if exchange_open:
            improvement = (f'Handling falls to {handling - 1} at size {3 * (city.size // 3 + 1)}.'
                           if handling else 'This market has reached the minimum handling charge.')
            route = (f'Trading capacity {market.venue_capacity(city)}. Handling {handling} gold for foreign sellers. {improvement} '
                     f'Local corruption {round(100 * corruption.get(city.id, 0))}%.')
            route += (' The designation is locked by trade activity.' if designation is not None and designation.locked
                      else ' You can choose a different market on this landmass until trade begins.')
        elif has_market and not merchant:
            route = 'This Marketplace provides standard city benefits. Merchant civilizations operate the exchanges.'
        elif has_market and not selectable and designation is not None:
            route = f'{market.cities[designation.city].name} is locked as the designated market on this landmass.'
        elif selectable:
            route = 'Designate this Marketplace to open trade on its landmass. The choice locks when trade or funding begins.'
        else:
            route = ('Build a Marketplace to make this city eligible to host trade.' if merchant else
                     'Build a Marketplace for standard city benefits.')
        revenue = record.foreign_fees + record.resale_margin + record.hosting_fees
        commission = sum(amount for (venue, operator, _), amount in market.book.commission_turns.items()
                         if (venue, operator) == (city.id, owner))
        state = ('Market + harbor' if has_market and port else 'Market · No harbor' if has_market
                 else 'Harbor · No market' if port else 'No market or harbor')
        if (city.x, city.y) in market.routes.trade_ports:
            state = 'Market + Trade Harbor' if has_market else 'Trade Harbor · No market'
            route += ' Sea freight and visiting-merchant imports cost less at this port.'
        if exchange_open:
            state += ' · Designated exchange'
        place = f'{city.name} · Size {city.size} · {state}'
        results = (f'Foreign buyers paid {record.foreign_fees} gold in fees. Resale profit {record.resale_margin} gold. '
                   f'Own purchases saved {record.waived_fees} gold in waived fees. '
                   f'Open listings earned {record.hosting_fees} gold in local fees. '
                   f'Trade agreements earned {gold_rate(commission)} gold for your treasury.')
        volume = (f'Shipments cleared {record.shipments} · Foreign purchases {record.foreign_buyers} · '
                  f'Delivered value {record.delivered_gold} gold. '
                  f'Leases {record.leases} · Food delivered {record.food} · Brokered resales {record.resales}.')
        row: dict[str, object] = {'id': '', 'label': f'{place} · {revenue} local gold · {gold_rate(commission)} treasury gold',
                                  'details': f'{results}\n{volume}\n{route}', 'city': city.id, 'action': ''}
        if exchange_open:
            row.update(desk='shop', city=city.id, venue=city.id, action='Visit this market')
        elif selectable:
            row.update(id=_designation_token(market, city), action='Designate for trade')
        rows.append(row)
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
        return advice_history(game, mark_read=request.get('mark_read') is True,
                              automatic_declines=session.controller.offer_history.notes)
    market = HarborMarket(game)
    book = market.book
    if book.leases or book.vendor_leases or book.warehouse:
        market.refresh_leases()
    active = _editable(session)
    deposit_gold = request.get('deposit_gold')
    if deposit_gold is not None and (page != 'credit' or accept or type(deposit_gold) is not int):
        raise ValueError('Enter whole treasury gold at the Credit desk.')
    if (accept or deposit_gold is not None) and not active:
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
    desk_data: dict[str, object] = {}
    if page == 'shop' or page in _LEGACY:
        shop_data = storefront(market, owner, selected, venue, accept, active, page)
    elif page == 'markets':
        if accept:
            city = next((city for city in market.city_lists.get(owner, ()) if _designation_token(market, city) == accept), None)
            if city is None:
                raise ValueError('Choose a current market designation.')
            market.designate(owner, city.id)
            notice = f'{city.name} is now your designated trade market on this landmass.'
        rows = _market_rows(market, owner)
    elif page == 'warehouse':
        desk_data = _warehouse_rows(market, owner, selected, venue, accept)
    elif page == 'recruitment':
        desk_data = _recruitment_desk(market, owner, selected, accept)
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
        deposits = _deposit_terms(market, owner)
        deposit = deposits.get(accept)
        if deposit_gold is not None:
            site = market.markets.get(venue)
            if site is None:
                raise ValueError('Choose a designated market for the deposit.')
            deposit = site, deposit_gold
        if deposit is not None:
            site, gold = deposit
            market.deposit(owner, site.id, gold)
            notice = f'Deposited {gold} treasury gold at {site.name}.'
            deposits = _deposit_terms(market, owner)
            accept = ''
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
        rows = [_deposit_row(token, market, owner, city, gold) for token, (city, gold) in deposits.items()]
        rows.extend(_credit_row(market, quote) for quote in loans)
        rows.extend(_borrow_row(market, quote, owner) for quote in borrowers)
    own_markets = sum(city.owner == owner for city in market.markets.values())
    ports = len(market.ports.get(owner, ()))
    merchant = owner in book.merchants
    status = '' if shop_data else _desk_help(market, owner, page, bool(rows))
    return {'enabled': True, 'editable': active, 'merchant': merchant, 'treasury': game.players[owner].gold,
            'sites': [], 'rows': rows,
            'pending': len(pending), 'market_receipts': book.receipts.get(owner, 0),
            'resale_margin': book.margins.get(owner, 0), 'markets': own_markets, 'harbors': ports,
            'status': status, 'notice': notice, **shop_data, **desk_data}


def _desk_help(market: HarborMarket, owner: int, page: str, has_rows: bool) -> str:
    game = market.game
    if page == 'markets':
        if not market.city_lists.get(owner):
            return 'Found a city to see where you could open a Marketplace.'
        guide = ('Designate one trade market per landmass. Trade activity locks its designation.'
                 if owner in market.book.merchants else 'Your Marketplaces provide standard city benefits.')
        since = market.book.accounts_since
        return guide + (f' City accounts began on turn {since}. Earlier national totals remain unassigned.'
                        if since is not None else '')
    if page == 'ledger':
        return 'Review receipts, leases and loan due dates. Cancel pending food before the harvest.'
    if page == 'warehouse':
        return ('Buy stock from a foreign market using gold held there. Use Market orders to fill foreign bids.'
                if owner in market.book.merchants else 'Cross-market stocking requires a merchant charter.')
    if any(loan.borrower == owner and loan.market is None for loan in game.diplomacy.loans):
        return 'You already owe a funding loan. Check the Ledger for its balance and due date.'
    if has_rows and owner in market.book.merchants:
        return 'Deposit treasury gold into a market account or choose a loan. Local balances can pay for trade at that market.'
    if has_rows:
        return 'Market loan principal stays at the lender’s market. Repay installments from national treasuries.'
    if owner not in market.book.merchants:
        return 'Merchant exchanges can offer local credit to visiting civilizations.'
    if not any(c.owner == owner for c in market.markets.values()):
        return 'Designate a trade market in My markets to operate your own credit desk.'
    if any(loan.borrower == owner for loan in game.diplomacy.loans):
        return 'You already owe a funding loan. Check the Ledger for its remaining balance and repayment date.'
    if sum(market.routes.can_deal(owner, p) for p in market.city_lists if p != owner) < 2:
        return 'Meet two peaceful trading partners. One must have spare cash and the other must need credit.'
    return 'No loan pair qualifies today. A cash-rich lender and a solvent borrower with good standing must agree to terms.'
