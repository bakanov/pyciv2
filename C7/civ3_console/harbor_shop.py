"""One physical marketplace, with distinct bids and a catalog for the receiving city."""
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from typing import TypedDict

from openciv3.cities import City
from openciv3.harbor_trade import HarborMarket, Shipment, VendorBid, point
from openciv3.trade_calculator import AGREEMENT_TURNS, REGULAR_IMPORT_PREMIUM, Freight, gold_rate

from .harbor_quotes import _harvest_outcome, _name, _resource_outcome


class OfferRow(TypedDict):
    id: str
    action: str
    button: str
    kind: str
    good: str
    icon: str
    resource_icon: int
    quantity: int
    price: int
    abstract: bool
    source: str
    label: str
    detail: str
    details: str
    breakdown: str
    supplier: str
    counterparty: str
    destination: str
    enabled: bool
    reason: str
    group: str


@dataclass
class Listing:
    kind: str
    quote: Shipment | VendorBid


def _venues(m: HarborMarket, trader: int) -> list[City]:
    return sorted((v for v in m.markets.values() if m.market_reachable(trader, v.id)),
                  key=lambda v: (v.owner != trader, v.name.casefold(), v.id))


def purchase_quotes(m: HarborMarket, dest: City, resource: int | None,
                    venue: int | None = None) -> list[Shipment]:
    if resource is None:
        offers = m.food_options(dest, sponsor=dest.owner, manual=True, venue=venue, include_unfunded=True)
    else:
        if resource not in m.resource_wanted(dest, manual=True):
            return []
        offers = m.options(dest, resource, 3 * m.benchmarks[resource], sponsor=dest.owner,
                           manual=True, venue=venue, include_unfunded=True)
    queued = {order.cargo for order in m.book.orders}
    return [quote for quote in offers if quote.cargo not in queued]


def _quotes(m: HarborMarket, owner: int, venue: City, dest: City | None) -> Iterator[Listing]:
    # Identical fungible deposits may represent alternative ways to sell the
    # last exportable copy. Show the best bid, then requote the remaining stock.
    bids: dict[tuple[int | None, int | None, int], VendorBid] = {}
    for bid in m.vendor_bids(owner, venue=venue.id):
        key = bid.order.resource, bid.order.source_city, bid.order.quantity
        old = bids.get(key)
        if old is None or (-bid.proceeds, bid.freight.weight, bid.order.origin) < (-old.proceeds, old.freight.weight, old.order.origin):
            bids[key] = bid
    for bid in bids.values():
        yield Listing('vendor_sale', bid)

    queued = {order.cargo for order in m.book.orders}
    inventory = m.surplus_resources(owner)
    supply_food = any(m.exportable_food(c) for c in m.city_lists.get(owner, ()))
    broker = owner in m.book.merchants and owner == venue.owner and m.book.available(owner, venue.id) > 0
    shipments: dict[tuple[str, int, int, int | None, int | None, int | None, int, bool], Shipment] = {}

    def add(kind: str, offers: list[Shipment]) -> None:
        for q in offers:
            lot = q.cargo
            if lot in queued:
                continue
            # Multiple deposits and harbor entry routes can be equivalent for the player.
            # Keep each named supplier, farm, recipient and lot size comparable.
            key = (kind, lot.buyer, lot.destination, lot.seller, lot.source_city, lot.resource, lot.quantity, lot.brokered)
            old = shipments.get(key)
            if old is None or q.rank() < old.rank():
                shipments[key] = q

    if dest is not None and m.routes.delivery(owner, point(venue), point(dest)) is not None:
        for resource in m.resource_wanted(dest, manual=True):
            add('purchase', purchase_quotes(m, dest, resource, venue.id))
        if dest in m.ports.get(owner, ()):
            add('food', purchase_quotes(m, dest, None, venue.id))

    for foreign, cities in m.city_lists.items():
        if foreign == owner or m.book.available(foreign, venue.id) <= 0 or not m.routes.can_deal(foreign, venue.owner):
            continue
        for city in cities:
            if m.routes.delivery(foreign, point(venue), point(city)) is None:
                continue
            wanted = m.resource_wanted(city) if inventory or broker else {}
            for resource, value in wanted.items():
                if resource in inventory:
                    add('sale', m.options(city, resource, value, sponsor=owner, sell=True, venue=venue.id))
                if broker:
                    add('resale', m.options(city, resource, value, sponsor=owner, broker=True, venue=venue.id))
            if city in m.ports.get(foreign, ()):
                if supply_food:
                    add('sale', m.food_options(city, sponsor=owner, sell=True, venue=venue.id))
                if broker:
                    add('resale', m.food_options(city, sponsor=owner, broker=True, venue=venue.id))
    for shipment_key, q in shipments.items():
        yield Listing(shipment_key[0], q)


def _identity(m: HarborMarket, owner: int, venue: City, listing: Listing) -> str:
    # Bind confirmation to the actual signed terms, turn and current local funds.
    payload = (m.game.turn, owner, venue.id, venue.owner, m.book.balance(owner, venue.id),
               m.book.available(owner, venue.id), listing.kind, asdict(listing.quote))
    packed = json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()
    return sha256(packed).hexdigest()[:32]


def _legs(f: Freight) -> str:
    paved = f' · Cobblestone steps {f.cobblestone}' if f.cobblestone else ''
    rail = f' · Rail steps {f.rail}' if f.rail else ''
    trail = f' · Off-road steps {f.off_road}' if f.off_road else ''
    shipping = f' ({f.discounted_water} at the Trade Harbor rate)' if f.discounted_water else ''
    return (f'Road steps {f.roads}{paved}{rail}{trail} · Water steps {f.water}{shipping} · '
            f'Port calls {f.domestic_ports} domestic / {f.foreign_ports} foreign.')


def _render(m: HarborMarket, owner: int, venue: City, listings: list[Listing], editable: bool) -> tuple[list[OfferRow], list[OfferRow]]:
    sell_rows: list[OfferRow] = []
    buy_rows: list[OfferRow] = []
    available = m.book.available(owner, venue.id)
    uses: dict[tuple[int, int], str] = {}
    cheapest: dict[tuple[int, int | None, int], int] = {}
    for item in listings:
        if item.kind in ('purchase', 'food') and isinstance(item.quote, Shipment):
            o = item.quote.cargo
            key = o.destination, o.resource, o.quantity
            cheapest[key] = min(cheapest.get(key, item.quote.price.buyer_cost), item.quote.price.buyer_cost)
    for item in listings:
        kind, q = item.kind, item.quote
        reason = '' if editable else 'You can confirm a trade during your turn.'
        buying = kind in ('purchase', 'food')
        if isinstance(q, VendorBid):
            order = q.order
            resource, qty = order.resource, order.quantity
            abstract = True
            supplier = other_party = 'Harbor merchants'
            source = (m.cities[order.source_city].name if order.source_city is not None
                      else f'deposit ({order.origin[0]}, {order.origin[1]})')
            destination, price = venue.name, q.proceeds
            button = 'Sell to merchants'
            detail = (f'Credit {price} gold to your account at {venue.name} now. '
                      + (f'Ship {qty} stored food from {source} immediately.' if resource is None else
                         f'Lease one surplus deposit for {AGREEMENT_TURNS} turns. Your last local copy stays available.'))
            stock = (f'{q.stock_at_quote} food in the source granary.' if resource is None else
                     f'{q.stock_at_quote - 1} exportable of {q.stock_at_quote} connected deposits.')
            breakdown = (f'{source} → {venue.name}. {stock} Merchants bid 85% of reference value. '
                         f'Net bid {q.proceeds} after freight {q.transport_cost}, '
                         f'handling {q.handling}, corruption {q.corruption_cost}, listing fee {q.fee} '
                         f'and commission {q.commission}.\n{_legs(q.freight)}')
        else:
            o, p = q.cargo, q.price
            resource, qty = o.resource, o.quantity
            dest = m.cities[o.destination]
            destination = dest.name
            abstract = o.seller is None
            supplier = _name(m, o.seller)
            other_party = supplier if buying else _name(m, o.buyer)
            if o.warehouse is not None:
                stored = next(lot for lot in m.book.warehouse if lot.id == o.warehouse)
                source = f'{venue.name} warehouse, stocked from {m.cities[stored.cargo.market].name}'
            elif abstract:
                origin = m.cities[o.entry_port].name if o.entry_port in m.cities else venue.name
                source = f'Harbor merchants at {origin}'
            elif o.source_city is not None:
                source = f'{m.cities[o.source_city].name} ({supplier})'
            else:
                source = f'{supplier} deposit ({o.origin[0]}, {o.origin[1]})'
            if buying:
                price = p.buyer_cost
                extra = price - cheapest[o.destination, resource, qty]
                comparison = f'{extra} more than the lowest quote' if extra else 'Lowest delivered price'
                button = 'Order food' if resource is None else 'Buy lease'
                if price and not m.book.opened(owner, venue.id):
                    reason = f'Fund your account at {venue.name} to unlock purchases here.'
                    if owner in m.book.merchants:
                        reason += ' You can deposit treasury gold at the Credit desk.'
                    short = price - m.book.balance(owner, venue.id)
                    if short > 0:
                        reason += f' This offer needs {short} more gold.'
                elif price > available:
                    reason = f'You need {price - available} more available gold at {venue.name}.'
                    if m.book.held(owner, venue.id):
                        reason += ' Open orders reserve some of your balance.'
                    else:
                        reason += ' Visit Credit to check funding options.'
                elif not m.funded(q):
                    reason = 'The broker needs more local gold to cover the wholesale price.'
                if resource is None:
                    effect = _harvest_outcome(m, dest, qty)
                    held = sum(order.cargo.quantity for order in m.book.orders if order.cargo.destination == dest.id)
                    if held:
                        effect += f' Another {held} food is already scheduled.'
                    terms = 'Gold is held here until the next harvest. Cancel in the Ledger to release it.'
                    if o.seller is not None and o.seller != o.buyer and o.warehouse is None:
                        terms += f' Supplies can repeat at this price for {AGREEMENT_TURNS} turns.'
                else:
                    if (dest.id, resource) not in uses:
                        uses[dest.id, resource] = _resource_outcome(m, dest, resource)
                    effect = uses[dest.id, resource]
                    terms = f'{AGREEMENT_TURNS}-turn lease. Losing the route can end it early.'
                detail = f'{comparison} for {destination}. {terms} {effect}'
            elif kind == 'resale':
                price = p.broker_gold
                button = 'Broker shipment'
                detail = (f'Buy wholesale for {p.seller_price} local gold and resell to {_name(m, o.buyer)}. '
                          f'Your account at {venue.name} earns the {p.broker_gold} gold margin.')
            else:
                price = p.seller_gold
                button = 'Sell food' if resource is None else 'Sell lease'
                detail = (f'Your {venue.name} account earns {price} gold from {_name(m, o.buyer)} '
                          + ('on delivery at the next harvest.' if resource is None else f'for a {AGREEMENT_TURNS}-turn lease.'))
            goods_price = p.abstract_gold + p.seller_price + p.broker_gold
            benchmark = ''
            if abstract:
                premium = m.import_premium(o)
                benchmark = (f' Visiting merchants charge a {premium}% premium on the higher of '
                             'the reference price and the cheapest peer delivery.')
                if premium < REGULAR_IMPORT_PREMIUM:
                    benchmark += ' The Trade Harbor reduced the premium.'
                if resource is not None:
                    benchmark += ' Strategic imports also cost more than the lowest peer price at this market.'
            seller = (f'Ask {p.seller_price} minus freight {p.seller_freight}, handling {p.handling}, '
                      f'corruption {p.corruption}, listing {p.market_fee} and seller commission {p.seller_commission}. '
                      f'The seller receives {p.seller_gold} gold.\n' if p.seller_price else '')
            domestic_costs = (f' + origin costs {p.seller_freight + p.handling + p.corruption}'
                              if o.seller == o.buyer else '')
            breakdown = (f'{source} via {venue.name} to {destination}.\n{seller}'
                         f'Buyer pays {goods_price} plus delivery freight {p.freight}{domestic_costs} '
                         f'and buyer commission {p.buyer_commission} = {p.buyer_cost} gold. '
                         f'Treasury commission {gold_rate(p.seller_rate + p.buyer_rate)} per active turn.\n'
                         f'{_legs(q.freight)}{benchmark}')
        rule = None if resource is None else m.game.scenario.rules.resources[resource]
        good = rule.name if rule else 'Food'
        group = good if rule else f'{qty} food'
        label = f'{price} gold  ·  {group} → {destination}  ·  {other_party}'
        token = _identity(m, owner, venue, item)
        row = OfferRow(id=token, action=token, button=button, kind=kind, good=good, icon=good,
                   resource_icon=rule.icon if rule else -1, quantity=qty, price=price, abstract=abstract,
                   source=source, label=label, detail=detail, details=detail, breakdown=breakdown, supplier=supplier,
                   counterparty=other_party, destination=destination, enabled=not reason, reason=reason, group=group)
        (buy_rows if buying else sell_rows).append(row)
    sell_rows.sort(key=lambda r: (r['kind'] == 'resale', r['good'] == 'Food', r['good'], -r['price'], r['label']))
    buy_rows.sort(key=lambda r: (r['good'] == 'Food', r['good'], r['quantity'], r['price'], r['label']))
    return sell_rows, buy_rows


def storefront(m: HarborMarket, owner: int, selected: int, venue_id: int,
               accept: str, editable: bool, page: str = 'shop') -> dict[str, object]:
    venues = _venues(m, owner)
    cities = m.city_lists.get(owner, [])
    venue = next((v for v in venues if v.id == venue_id), None)
    if venue_id >= 0 and venue is None:
        raise ValueError('This market is no longer reachable. Choose another market.')
    if venue is None:
        venue = next((v for v in venues if v.id == selected), venues[0] if venues else None)
    dest = next((c for c in cities if c.id == selected), None)
    if selected >= 0 and dest is None:
        raise ValueError('This receiving city is no longer yours.')
    if dest is None and venue is not None:
        reachable = [c for c in cities if m.routes.delivery(owner, point(venue), point(c)) is not None]
        dest = next((c for c in reachable if c.id == venue.id), reachable[0] if reachable else None)
    current = venue.id if venue else -1
    listings = list(_quotes(m, owner, venue, dest)) if venue else []
    notice = ''
    aliases = {'resources': ('purchase',), 'food': ('food',), 'sell': ('vendor_sale', 'sale'), 'resell': ('resale',)}
    if accept:
        item = next((x for x in listings if venue and _identity(m, owner, venue, x) == accept
                     and (page == 'shop' or x.kind in aliases[page])), None)
        if item is None or venue is None:
            raise ValueError('The quote changed. Select a current offer at this market.')
        q = item.quote
        if isinstance(q, VendorBid):
            previous = m.book.balance(owner, current)
            m.sell_to_vendor(q)
            notice = f'Sold. {m.book.balance(owner, current) - previous} gold credited at {venue.name}.'
        else:
            o = q.cargo
            if q.price.buyer_cost and not m.book.opened(o.buyer, current):
                raise ValueError(f'Insufficient market balance. Fund the account at {venue.name} to unlock purchases.')
            if m.book.available(o.buyer, current) < q.price.buyer_cost:
                raise ValueError(f'Insufficient market balance at {venue.name}.')
            if o.resource is None:
                m.schedule_food(q, owner)
                buyer = 'Your account' if o.buyer == owner else f'{_name(m, o.buyer)}’s account'
                notice = f'Food scheduled. {buyer} holds {q.price.buyer_cost} gold at {venue.name} until harvest.'
            else:
                m.settle(q, lease_starts_next_turn=True)
                change = q.price.buyer_cost if item.kind == 'purchase' else (q.price.seller_gold if item.kind == 'sale' else q.price.broker_gold)
                verb = 'spent' if item.kind == 'purchase' else 'earned'
                notice = (f'{m.game.scenario.rules.resources[o.resource].name} leased to {m.cities[o.destination].name}. '
                          f'{change} gold {verb} at {venue.name}.')
                if owner == venue.owner and q.price.market_fee:
                    notice += f' Your account also received the {q.price.market_fee} gold seller listing fee.'
        listings = list(_quotes(m, owner, venue, dest))

    left, right = _render(m, owner, venue, listings, editable) if venue else ([], [])
    rows = [r for r in (*left, *right) if page == 'shop' or r['kind'] in aliases[page]]
    balance, available = m.book.balance(owner, current), m.book.available(owner, current)
    funding = ('Deposit treasury gold at the Credit desk, sell cargo or arrange local credit.'
               if owner in m.book.merchants else 'Sell cargo or arrange local credit to fund your account.')
    if venue is None:
        status = ('Designate a Marketplace in My markets, or connect to a merchant’s exchange by road or harbor.'
                  if owner in m.book.merchants else 'Connect to a merchant’s exchange by road or harbor.')
    elif not m.book.opened(owner, current):
        status = funding
    elif not available:
        status = funding
    else:
        status = f'Goods are priced in {venue.name} gold. A food order holds its price until harvest.'
    sell_hint = 'Connect a surplus deposit or a city with stored food to this market.'
    buy_hint = 'No suppliers can deliver a new good here. Try another destination or market.'
    if venue is None:
        sell_hint = buy_hint = status
    elif dest is None or m.routes.delivery(owner, point(venue), point(dest)) is None:
        buy_hint = f'Connect the receiving city to {venue.name} by road or harbor, or choose another city.'
    elif dest not in m.ports.get(owner, ()):
        buy_hint += ' Food deliveries need a receiving harbor.'
    return dict(sell_hint=sell_hint, buy_hint=buy_hint, venue=current, venue_name=venue.name if venue else '', balance=balance, available=available,
                first_sale_required=owner not in m.book.merchants and not m.book.opened(owner, current),
                held=m.book.held(owner, current),
                city=dest.id if dest else -1, sites=[dict(id=c.id, name=c.name) for c in cities],
                venues=[dict(id=v.id, name=v.name, balance=m.book.balance(owner, v.id), available=m.book.available(owner, v.id),
                             detail=f'{_name(m, v.owner)} · Size {v.size} · {round(100*m.corruption.get(v.id, 0))}% corruption')
                        for v in venues],
                sell_rows=left, buy_rows=right, rows=rows, notice=notice, status=status,
                pending=sum(o.sponsor == owner for o in m.book.orders))
