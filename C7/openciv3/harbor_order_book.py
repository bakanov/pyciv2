"""Public bids, asks and settlement at a city's Marketplace."""

from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Iterator

from .cities import City
from .harbor_trade import HarborMarket, Shipment, point
from .harbor_policy import policy_for, working_balance
from .harbor_trade_state import (
    ASK_FEE as ASK_FEE,
    BID_FEE as BID_FEE,
    MATCH_FEE as MATCH_FEE,
    Cargo,
    LOCAL_LISTING_TURNS,
    MarketAccount,
    MarketNotice,
    Point,
    StandingListing,
)
from .trade_calculator import AGREEMENT_TURNS, Freight, gold_rate, market_handling


@dataclass(frozen=True)
class ListingChoice:
    city: int
    resource: int | None
    quantity: int
    suggested_limit: int
    origin: Point | None = None
    minimum: int = 0


def _notice(
    m: HarborMarket,
    market: int,
    host: int,
    recipients: set[int],
    kind: str,
    message: str,
    amount: int = 0,
    payer: int | None = None,
) -> None:
    book = m.book
    book.market_events.append(
        MarketNotice(
            book.next_event_id,
            m.game.turn,
            market,
            host,
            frozenset(recipients | {host}),
            kind,
            message,
            amount,
            payer,
        )
    )
    book.next_event_id += 1
    if len(book.market_events) > 400:
        # Keep the latest journal plus any notice the human has not acknowledged.
        book.market_events[:-400] = [
            e
            for e in book.market_events[:-400]
            if e.id > book.notice_read_id and m.game.human_player in e.recipients
        ]
    book.record(m.game.turn, recipients | {host}, message)


def _name(m: HarborMarket, owner: int) -> str:
    return m.game.scenario.civilizations[owner].name


def _good(m: HarborMarket, resource: int | None, quantity: int) -> str:
    return f'{quantity} food' if resource is None else m.game.scenario.rules.resources[resource].name


def _can_offer_food(m: HarborMarket, owner: int, venue: int, city: int) -> bool:
    source, host = m.cities[city], m.markets[venue]
    if point(source) in m.routes.ports or not m.book.merchants.isdisjoint((owner, host.owner)):
        return True
    # A merchant buyer can arrange land collection even when its supplier
    # and the operator of the chosen venue are ordinary civilizations.
    return any(buyer != owner and m.routes.can_deal(buyer, host.owner) and not m.routes.restricted(buyer,owner)
               and m.routes.delivery(buyer, point(source), point(host)) is not None
               and any(m.routes.delivery(buyer, point(host), point(port)) is not None for port in m.ports.get(buyer, ()))
               for buyer in m.book.merchants)


def listing_choices(market: HarborMarket, owner: int, venue: int, side: str, *,
                    origin: Point | None = None) -> list[ListingChoice]:
    m = market
    venue_city = m.markets.get(venue)
    if (
        side not in ('ask', 'bid')
        or venue_city is None
        or owner not in m.city_lists
        or not m.game.players[owner].included
        or not m.game.players[venue_city.owner].included
        or not m.routes.can_deal(owner, venue_city.owner)
    ):
        return []
    m._ensure_stock()
    rows: list[ListingChoice] = []
    for city in m.city_lists[owner]:
        if m.routes.delivery(owner, point(city), point(venue_city)) is None:
            continue
        if side == 'bid':
            for resource in sorted(m.resource_wanted(city, manual=True)):
                rows.append(ListingChoice(city.id, resource, 1, m.benchmarks[resource] + 8))
            if point(city) in m.routes.ports:
                for q in range(1, m.food_wanted(city)[0] + 1):
                    rows.append(ListingChoice(city.id, None, q, 2 * q + 6))
        else:
            segment = m.network(owner).segments[owner].get(city.id)
            for resource, deposits in sorted(m._deposit_stock(owner).items()):
                lots = [
                    d
                    for d in deposits
                    if segment is not None
                    and d.component == segment.network_id
                    and (origin is None or d.point == origin)
                    and m._remaining(d) > 1
                    and m.routes.delivery(owner, d.point, point(venue_city)) is not None
                ]
                if lots:
                    lot = min(lots, key=lambda d: (m.routes.delivery(owner, d.point, point(venue_city)) or Freight()).weight)
                    route = m.routes.delivery(owner, lot.point, point(venue_city))
                    assert route is not None
                    costs = m.selling_costs(venue_city, owner, route)
                    minimum = costs.floor(m.seller_reservation(lot), AGREEMENT_TURNS)
                    rows.append(ListingChoice(city.id, resource, 1, minimum + 2, lot.point, minimum))
            if (origin is None or point(city) == origin) and _can_offer_food(m, owner, venue, city.id):
                for q in range(1, min(6, m.exportable_food(city)) + 1):
                    route = m.routes.delivery(owner, point(city), point(venue_city))
                    assert route is not None
                    costs = m.selling_costs(venue_city, owner, route)
                    minimum = costs.floor(q, 1)
                    rows.append(ListingChoice(city.id, None, q, max(2 * q, minimum + 1), point(city), minimum))
    return [
        r
        for r in rows
        if not any(
            (o.owner, o.market, o.side, o.city, o.resource) == (owner, venue, side, r.city, r.resource)
            for o in m.book.listings
        )
    ]


def post_listing(
    market: HarborMarket,
    owner: int,
    venue: int,
    side: str,
    city: int,
    resource: int | None,
    quantity: int,
    limit: int,
    *,
    duration: int = LOCAL_LISTING_TURNS,
    seek_hub: bool = True,
    allow_unfunded: bool = False,
    automated: bool = False,
) -> StandingListing:
    if type(limit) is not int or type(duration) is not int or not 1 <= limit <= 9999 or not 1 <= duration <= 20:
        raise ValueError('Enter a limit of 1–9999 gold and a duration of 1–20 turns.')
    if type(quantity) is not int or not 1 <= quantity <= 6 or (resource is not None and quantity != 1):
        raise ValueError('Choose one resource lease or a food lot of 1–6.')
    # Outside the economic round, recheck diplomacy, routes and supply on a fresh market.
    m = market if market.during_round else HarborMarket(market.game)
    chosen = next(
        (
            r
            for r in listing_choices(m, owner, venue, side)
            if (r.city, r.resource, r.quantity) == (city, resource, quantity)
        ),
        None,
    )
    if chosen is None:
        raise ValueError('The city, route or uncommitted lot is unavailable, or already listed.')
    if limit < chosen.minimum:
        raise ValueError(f'The minimum ask is {chosen.minimum} gold after freight, market costs and commission.')
    book = m.book
    host = m.markets[venue].owner
    row = StandingListing(
        book.next_listing_id,
        owner,
        venue,
        host,
        side,
        city,
        resource,
        quantity,
        limit,
        m.game.turn,
        m.game.turn + duration,
        chosen.origin,
        seek_hub and owner == host,
        automated=automated,
    )
    if row.hold and (not book.opened(owner, venue) or book.available(owner, venue) < row.hold):
        if not allow_unfunded or m.game.is_human_controlled(m.game.players[owner]):
            raise ValueError(f'Insufficient market funds. Keep {row.hold} gold available in this account.')
        row = replace(row, funded_bid=False)
    venue_name = m.markets[venue].name
    home = host == m.game.human_player
    market_name = f'{"your" if home else "the"} market in {venue_name}'
    new_visitor = owner != host and not (
        any(o.market == venue and o.market_owner == host and o.owner == owner for o in book.listings)
        or any(
            h.cargo.market == venue and h.cargo.market_owner == host and owner in (h.cargo.seller, h.cargo.buyer)
            for h in book.hosting_contracts
        )
    )
    m.begin_trading(venue)
    book.listings.append(row)
    book.next_listing_id += 1
    trader = _name(m, owner)
    good = _good(m, resource, quantity)
    offer = f'offers {good} for at least {limit} gold' if side == 'ask' else f'bids up to {limit} gold for {good}'
    if new_visitor:
        text = f'{trader} joined {market_name} and {offer}.'
    else:
        text = f'{trader} {offer} at {market_name}.'
    if row.host_fee:
        text += (
            f' {"You can earn" if home else venue_name + " can earn"} {row.host_fee} gold per funded turn '
            'while the listing stays open.'
        )
    _notice(m, venue, host, {owner}, 'posted', text)
    return row


def cancel_listing(market: HarborMarket, owner: int, listing_id: int) -> None:
    row = next((o for o in market.book.listings if o.id == listing_id and o.owner == owner), None)
    if row is None:
        raise ValueError('This is not one of your open listings.')
    market.book.listings.remove(row)
    venue = market.cities.get(row.market)
    _notice(
        market,
        row.market,
        row.market_owner,
        {owner},
        'cancelled',
        f'{_name(market, owner)} withdrew the {"offer" if row.side == "ask" else "bid"} '
        f'for {_good(market, row.resource, row.quantity)} at {venue.name if venue else "the former market"}.',
    )


@contextmanager
def _release(m: HarborMarket, *rows: StandingListing) -> Iterator[None]:
    # Requote using the resources and gold reserved for these exact orders.
    for row in rows:
        m.book.listings.remove(row)
    try:
        yield
    finally:
        m.book.listings.extend(rows)
        m.book.listings.sort(key=lambda r: r.id)


def _eligible(m: HarborMarket, row: StandingListing) -> bool:
    venue, city = m.markets.get(row.market), m.cities.get(row.city)
    if (venue is None or venue.owner != row.market_owner or city is None or city.owner != row.owner
            or m.game.turn > row.expires or not m.routes.can_deal(row.owner, row.market_owner)
            or not m.game.players[row.owner].included
            or m.routes.delivery(row.owner, point(city), point(venue)) is None):
        return False
    with _release(m, row):
        if row.hold and (not m.book.opened(row.owner, row.market) or m.book.available(row.owner, row.market) < row.hold):
            return False
        if row.resource is None:
            if row.side == 'bid':
                return point(city) in m.routes.ports and m.food_wanted(city)[0] >= row.quantity
            return (row.origin == point(city) and _can_offer_food(m, row.owner, row.market, city.id)
                    and m.exportable_food(city) >= row.quantity)
        if row.resource not in m.benchmarks or not m.known(row.owner, row.resource):
            return False
        if row.side == 'bid':
            return not m.network(row.owner).resources_available(city).get(row.resource)
        segment = m.network(row.owner).segments[row.owner].get(city.id)
        return segment is not None and any(
            d.point == row.origin and d.component == segment.network_id and m._remaining(d) > 1
            and m.routes.delivery(row.owner, d.point, point(venue)) is not None
            for d in m._deposit_stock(row.owner).get(row.resource, ())
        )


def _fee(m: HarborMarket, venue: int, host: int, owner: int, amount: int, reason: str) -> bool:
    if owner == host or not m.book.opened(owner, venue) or m.book.available(owner, venue) < amount:
        return False
    book = m.book
    book.wallets[owner, venue].hosting_paid += amount
    book.service_fee(host, venue, amount)
    book.receipts[host] = book.receipts.get(host, 0) + amount
    book.accounts.setdefault((venue, host), MarketAccount()).hosting_fees += amount
    key = venue, host, m.game.turn
    book.hosting_income[key] = book.hosting_income.get(key, 0) + amount
    _notice(
        m,
        venue,
        host,
        {owner},
        'hosting_fee',
        f'{m.market_buildings[venue].name} earned {amount} gold from ' f'{_name(m, owner)} for {reason}.',
        amount,
        owner,
    )
    return True


def _settle(m: HarborMarket, q: Shipment, *rows: StandingListing) -> None:
    for row in rows:
        m.book.listings.remove(row)
    c = q.cargo
    try:
        m.settle(q, sign_food=c.seller is not None)
    except ValueError:
        m.book.listings.extend(rows)
        m.book.listings.sort(key=lambda r: r.id)
        raise
    host_name = m.markets[c.market].name
    home = c.market_owner == m.game.human_player
    rate = q.price.seller_rate + q.price.buyer_rate
    phrase = 'per delivery' if c.resource is None else 'per active turn for up to 20 turns'
    recipient = 'Your treasury earns' if home else f'{_name(m, c.market_owner)} earns for its treasury'
    income = (f' {recipient} '
              f'{gold_rate(rate)} gold {phrase}.' if rate else '')
    source = _name(m, c.seller) if c.seller is not None else 'visiting merchants'
    participants = {c.buyer, c.seller} if c.seller is not None else {c.buyer}
    proceeds = f' The seller receives {q.price.seller_gold} gold.' if c.seller is not None else ''
    _notice(
        m,
        c.market,
        c.market_owner,
        participants,
        'filled',
        f'{_name(m, c.buyer)} buys {_good(m, c.resource, c.quantity)} from {source} '
        f'at {"your" if home else "the"} market in {host_name} for {q.price.buyer_cost} gold delivered.{proceeds}{income}',
    )


def _can_fill(m: HarborMarket, q: Shipment, cap: int) -> bool:
    return q.price.buyer_cost <= cap and m.funded(q)


def _visiting_import(m: HarborMarket, row: StandingListing) -> Shipment | None:
    if not row.automated or row.side != 'bid' or m.game.is_human_controlled(m.game.players[row.owner]):
        return None
    with _release(m, row):
        city = m.cities[row.city]
        if m.game.turn < row.created + 2 and (row.resource is not None or m.food_wanted(city)[1] >= 0):
            return None
        quotes = m.options(city, row.resource, row.limit + 1, row.quantity, sponsor=row.owner, venue=row.market)
        return min((q for q in quotes if q.cargo.seller is None and _can_fill(m, q, row.limit)),
                   key=Shipment.rank, default=None)


def _pair(m: HarborMarket, ask: StandingListing, bid: StandingListing) -> Shipment | None:
    if (
        ask.owner == bid.owner
        or ask.origin is None
        or (ask.market, ask.resource, ask.quantity) != (bid.market, bid.resource, bid.quantity)
    ):
        return None
    with _release(m, ask, bid):
        c = Cargo(
            bid.owner,
            bid.city,
            bid.market,
            bid.market_owner,
            ask.owner,
            ask.origin,
            ask.city if ask.resource is None else None,
            ask.resource,
            ask.quantity,
            introduced=True,
        )
        q = m.evaluate(c, bid.limit, posted_price=ask.limit)
        return q if q is not None and _can_fill(m, q, bid.limit) else None


def _ai_take(m: HarborMarket, row: StandingListing) -> tuple[Shipment, StandingListing | None] | None:
    if row.side == 'ask' and row.origin is None:
        return None
    if row.side == 'bid' and m.book.available(row.owner, row.market) + row.hold == 0:
        return None
    quotes: list[tuple[Shipment, StandingListing | None]] = []
    eligible = [owner for owner in sorted(m.city_lists) if owner != row.owner
                and not m.game.is_human_controlled(m.game.players[owner])
                and m.game.players[owner].included and m.routes.can_deal(owner, row.market_owner)]
    with _release(m, row):
        for owner in eligible:
            if row.side == 'ask':
                if not m.book.opened(owner, row.market):
                    continue
                assert row.origin is not None
                for city in m.city_lists[owner]:
                    if not any(v.id == row.market for v in preferred_markets(m, city, owner)):
                        continue
                    if row.resource is None:
                        if m.food_wanted(city)[0] < row.quantity:
                            continue
                        value = 4 * row.quantity + 6 * (city.food_stored + m.food(city).surplus < 0)
                    else:
                        value = m.resource_wanted(city).get(row.resource, 0)
                    if value <= 0:
                        continue
                    cargo = Cargo(owner, city.id, row.market, row.market_owner, row.owner, row.origin,
                                  row.city if row.resource is None else None, row.resource, row.quantity, introduced=True)
                    q = m.evaluate(cargo, value, posted_price=row.limit)
                    if q is not None and q.price.buyer_gain > 0 and _can_fill(m, q, value):
                        quotes.append((q, None))
                continue

            flexible = row.automated and m.game.turn >= row.created + 2
            if flexible and row.market_owner not in m.book.merchants and not m.routes.can_deal(row.owner, owner):
                continue
            redirected = None
            if flexible:
                redirected = next((offer for offer in m.book.listings if offer.owner == owner
                                   and offer.automated and offer.side == 'ask' and offer.market != row.market
                                   and offer.resource == row.resource and offer.created < m.game.turn), None)
            # A quote can use stock released by a standing offer only when
            # it fills that exact lot and retires the offer with the sale.
            for prior in (None, redirected) if redirected is not None else (None,):
                with _release(m, *((prior,) if prior is not None else ())):
                    for lot in listing_choices(m, owner, row.market, 'ask', origin=prior.origin if prior else None):
                        if (lot.resource, lot.quantity) != (row.resource, row.quantity) or lot.origin is None:
                            continue
                        if not flexible and not any(v.id == row.market for v in preferred_markets(m, m.cities[lot.city], owner)):
                            continue
                        cargo = Cargo(row.owner, row.city, row.market, row.market_owner, owner, lot.origin,
                                      lot.city if lot.resource is None else None, lot.resource, lot.quantity, introduced=True)
                        q = m.evaluate(cargo, row.limit, posted_price=lot.suggested_limit)
                        if q is not None and q.price.seller_gain > 0 and _can_fill(m, q, row.limit):
                            quotes.append((q, prior))
    return min(quotes, key=lambda candidate: candidate[0].rank(), default=None)


def preferred_markets(m: HarborMarket, city: City, owner: int, *, move_from: City | None = None) -> list[City]:
    """Start at a reachable domestic market. The fallback is a larger chartered market."""
    reachable = [(venue, freight) for venue in m.markets.values()
                 if m.routes.can_deal(owner, venue.owner)
                 and (freight := m.routes.delivery(owner, point(city), point(venue))) is not None]
    home = [(venue, freight) for venue, freight in reachable if venue.owner == owner]
    if move_from is None and home:
        return [v for v, _ in sorted(home, key=lambda x: (x[1].weight, -x[0].size, x[0].id))]
    hubs = [(v, f) for v, f in reachable if v.owner != owner and v.owner in m.book.merchants
            and (move_from is None or m.venue_capacity(v) > m.venue_capacity(move_from))]
    return [v for v, _ in sorted(hubs, key=lambda x: (x[1].gold + market_handling(x[0].size)
            + m.commission(x[0].owner, owner), -x[0].size, x[0].id))]


def _working_gold(m: HarborMarket, owner: int, venue: int, target: int, *, seed: bool = False) -> int:
    available = m.book.available(owner, venue)
    if available >= target:
        return available
    # Sell deliverable stored grain before tying up a deposit. Never promise
    # anything which is already reserved by another deal or order.
    quotes = m.vendor_bids(owner, venue=venue)
    sales = [b for b in quotes
             if b.order.source_city is not None
             and m.cities[b.order.source_city].food_stored - b.order.quantity
             >= max(2, m.food(m.cities[b.order.source_city]).food_box // 3)]
    if sales:
        m.sell_to_vendor(sales[0])
    elif seed and not m.book.opened(owner, venue):
        commodities = {b.order.resource for b in quotes if b.order.resource is not None}
        if len(commodities) >= 2:
            # Sell one less useful surplus in the local shop to open working capital.
            liquid = [b for b in quotes if b.order.resource is not None and b.order.resource not in m.strategic]
            if liquid:
                m.sell_to_vendor(liquid[0])
    available = m.book.available(owner, venue)
    if available < target:
        from .harbor_credit import draw_market_credit, market_credit_options
        offer = next(iter(market_credit_options(m, owner, venue=venue)), None)
        if offer is not None and available + offer.principal >= target:
            draw_market_credit(m, offer)
    return m.book.available(owner, venue)


def _relocate(m: HarborMarket, row: StandingListing) -> bool:
    city = m.cities.get(row.city)
    old = m.cities.get(row.market)
    if not row.seek_hub or city is None or city.owner != row.owner or old is None:
        return False
    m.book.listings.remove(row)
    for venue in preferred_markets(m, city, row.owner, move_from=old):
        lot = next((lot for lot in listing_choices(m, row.owner, venue.id, row.side)
                    if (lot.city, lot.resource, lot.quantity) == (row.city, row.resource, row.quantity)), None)
        if lot is None:
            continue
        limit = max(lot.suggested_limit, row.limit) if row.side == 'ask' else row.limit
        automated = not m.game.is_human_controlled(m.game.players[row.owner])
        if row.side == 'bid' and m.book.available(row.owner, venue.id) < limit + BID_FEE:
            if not automated:
                continue
            cash = _working_gold(m, row.owner, venue.id, limit + BID_FEE)
            usual = m.benchmarks[row.resource] if row.resource is not None else row.quantity * 2
            if cash - BID_FEE >= usual:
                limit = min(limit, cash - BID_FEE)
        post_listing(m, row.owner, venue.id, row.side, row.city, row.resource, row.quantity, limit,
                     seek_hub=False, allow_unfunded=automated, automated=row.automated)
        _notice(m, row.market, row.market_owner, {row.owner}, 'moved',
                f'{_name(m, row.owner)} moved the {_good(m, row.resource, row.quantity)} '
                f'{"offer" if row.side == "ask" else "bid"} from {old.name} to {venue.name} after '
                f'{m.game.turn - row.created} turns without a match.')
        return True
    m.book.listings.append(row)
    return False


def _visits(m: HarborMarket) -> None:
    """Post real bids and scarce supply at the trader's first reachable market."""
    for owner, cities in m.city_lists.items():
        player = m.game.players[owner]
        if m.game.is_human_controlled(player) or not player.included or player.defeated:
            continue
        offered = {r.resource for r in m.book.listings if r.owner == owner and r.side == 'ask'}
        bidding = {r.resource for r in m.book.listings if r.owner == owner and r.side == 'bid'}
        plans: list[tuple[int, int, int, int | None]] = []
        venues_by_city = {c.id: preferred_markets(m, c, owner) for c in cities}
        choices: dict[tuple[int, str], list[ListingChoice]] = {}

        def lots(venue: int, side: str) -> list[ListingChoice]:
            if (venue, side) not in choices:
                choices[venue, side] = listing_choices(m, owner, venue, side)
            return choices[venue, side]

        for city in cities:
            if not (venues := venues_by_city[city.id]):
                continue
            venue = venues[0]
            for resource, value in m.resource_wanted(city).items():
                plans.append((value, city.id, venue.id, resource))
            if point(city) in m.routes.ports and m.food_wanted(city)[0] >= 2:
                # Favor food that saves a harvest or prevents a shortage.
                needed, balance, target = m.food_wanted(city)
                surplus = m.food(city).surplus
                remaining = max(0, target - balance)
                saved = ((remaining + surplus - 1) // surplus
                         - (max(0, remaining - needed) + surplus - 1) // surplus) if surplus > 0 else int(0 < remaining <= needed)
                hub = owner in m.book.merchants and venue.owner == owner
                worth = (needed * (3 + hub) + (3 + 2 * hub) * saved
                         + 25 * int(balance < 0 <= balance + needed)
                         + 3 * int(target > 0 and balance + needed >= target))
                if city.disorder and balance >= 0:
                    worth //= 2
                value = (worth * policy_for(m.game, owner).growth + 50) // 100
                plans.append((value, city.id, venue.id, None))
        for place in sorted({p[2] for p in plans}):
            target = working_balance(max(p[0] for p in plans if p[2] == place), policy_for(m.game, owner).reserve)
            _working_gold(m, owner, place, target, seed=True)

        for city in cities:
            if not (venues := venues_by_city[city.id]):
                continue
            venue = venues[0]
            for lot in reversed(lots(venue.id, 'ask')):
                if lot.city != city.id or lot.resource in offered or (lot.resource is None and lot.quantity < 2):
                    continue
                try:
                    post_listing(m, owner, venue.id, 'ask', city.id, lot.resource, lot.quantity, lot.suggested_limit,
                                 automated=True)
                except ValueError:
                    # An earlier listing can claim this site's last surplus.
                    continue
                offered.add(lot.resource)

        for value, destination, place, wanted in sorted(plans, key=lambda p: (-p[0], p[1], p[2], p[3] or 0)):
            if wanted in bidding:
                continue
            choices_here = [lot for lot in lots(place, 'bid') if (lot.city, lot.resource) == (destination, wanted)]
            if not choices_here:
                continue
            lot = max(choices_here, key=lambda lot: lot.quantity)
            typical = m.benchmarks[wanted] if wanted is not None else 2 * lot.quantity
            if value <= typical:
                continue
            post_listing(m, owner, place, 'bid', destination, wanted, lot.quantity, value - 1, allow_unfunded=True,
                         automated=True)
            bidding.add(wanted)


def _expire(m: HarborMarket, row: StandingListing, reason: str) -> None:
    m.book.listings.remove(row)
    city = m.cities.get(row.market)
    where = city.name if city else 'the former market'
    side = 'offer' if row.side == 'ask' else 'bid'
    good = _good(m, row.resource, row.quantity)
    _notice(m, row.market, row.market_owner, {row.owner}, 'expired',
            f'{_name(m, row.owner)}’s {side} for {good} at {where} {reason}. Its reservation was released.')


def clear_listings(market: HarborMarket, *, ai_visits: bool = True) -> None:
    """One clearing per harvest. Posted orders wait until the following harvest."""
    m = market if market.during_round else HarborMarket(market.game, during_round=True)
    b = m.book
    if b.last_listing_round >= m.game.turn:
        return
    m._ensure_stock()
    if b.food_turn != m.game.turn:
        b.food.clear()
        b.food_turn = m.game.turn
    b.last_listing_round = m.game.turn
    for contract in list(b.hosting_contracts):
        c = contract.cargo
        venue = m.market_buildings.get(c.market)
        valid = (
            venue is not None
            and venue.owner == c.market_owner
            and contract.expires > m.game.turn
            and any(l.cargo == c and l.expires == contract.expires for l in b.leases)
            and m._freight(c, introduced=True, existing=True) is not None
        )
        if valid and _fee(m, c.market, c.market_owner, contract.payer, MATCH_FEE, 'an active resource lease'):
            continue
        reason = (
            'the lease expired'
            if contract.expires <= m.game.turn
            else (
                'the market closed or changed hands'
                if venue is None or venue.owner != c.market_owner
                else (
                    'the route or surplus supply is unavailable'
                    if not valid
                    else 'the payer no longer had enough local gold'
                )
            )
        )
        b.hosting_contracts.remove(contract)
        # Listed leases use the venue as their clearing house. Its continuing
        # service ends when that venue, its route, or the agreed payment fails.
        b.leases = [l for l in b.leases if l.cargo != c or l.expires != contract.expires]
        m.refresh_leases()
        _notice(
            m,
            c.market,
            c.market_owner,
            {c.buyer, contract.payer, c.seller if c.seller is not None else c.market_owner},
            'contract_ended',
            f'The {MATCH_FEE} gold per turn for hosting the {_good(m,c.resource,1)} lease ended because {reason}.',
        )
    for row in list(b.listings):
        if not _eligible(m, row):
            _expire(m, row, 'can no longer be filled')
    due = [o for o in b.listings if o.created < m.game.turn]
    financed: set[tuple[int, int]] = set()
    for row in due[:]:
        if not row.funded_bid:
            account = row.owner, row.market
            if account not in financed:
                _working_gold(m, *account, row.limit + row.host_fee)
                financed.add(account)
            if b.available(row.owner, row.market) >= row.limit + row.host_fee:
                backed = replace(row, funded_bid=True)
                b.listings[b.listings.index(row)] = backed
                due[due.index(row)] = backed
    # Price, time, then unique ID give deterministic priority at a venue.
    bids = sorted((o for o in due if o.side == 'bid'), key=lambda o: (-o.limit, o.created, o.id))
    asks = sorted((o for o in due if o.side == 'ask'), key=lambda o: (o.limit, o.created, o.id))
    for bid in bids:
        if not _eligible(m, bid):
            continue
        options = [
            (q, ask)
            for ask in asks
            if (ask.market, ask.resource, ask.quantity) == (bid.market, bid.resource, bid.quantity)
            and ask.owner != bid.owner and ask in b.listings and _eligible(m, ask)
            and (q := _pair(m, ask, bid)) is not None
        ]
        if options:
            q, ask = min(options, key=lambda pair: (pair[0].price.buyer_cost, pair[1].created, pair[1].id))
            _settle(m, q, bid, ask)
    for row in sorted(due, key=lambda r: r.id):
        if row not in b.listings:
            continue
        # A previous fill may have supplied this city or invalidated a remaining lot.
        if not _eligible(m, row):
            _expire(m, row, 'can no longer be filled')
            continue
        if (take := _ai_take(m, row)) is not None:
            q, redirected = take
            _settle(m, q, row, *((redirected,) if redirected else ()))
            continue
        if (row.side == 'bid' and row.market_owner in b.merchants
                and (row.stock_authorized or not m.game.is_human_controlled(m.game.players[row.market_owner]))):
            from .harbor_warehouse import fulfill_bid
            if fulfill_bid(m, row):
                continue
        if (q := _visiting_import(m, row)) is not None:
            _settle(m, q, row)
            continue
        if row.host_fee:
            with _release(m, row):
                _fee(m, row.market, row.market_owner, row.owner, row.host_fee,
                     'an open sale offer' if row.side == 'ask' else 'an open buy order')
        if m.game.turn >= row.expires or not _eligible(m, row):
            if m.game.turn >= row.expires and _relocate(m, row):
                continue
            _expire(m, row, 'expired' if m.game.turn >= row.expires else 'can no longer be filled')
    if ai_visits:
        _visits(m)
