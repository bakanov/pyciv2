"""Offer and order controls for the graphical Harbor Exchange."""
from collections.abc import Mapping
from dataclasses import replace

from openciv3.harbor_order_book import _release, cancel_listing, listing_choices, post_listing
from openciv3.harbor_trade import HarborMarket
from openciv3.harbor_trade_state import ASK_FEE, BID_FEE, Cargo
from openciv3.harbor_warehouse import Procurement, sources_for_bid
from openciv3.trade_calculator import AGREEMENT_TURNS, gold_rate

from .harbor_quotes import _name
from .harbor_shop import _venues


def _integer(values: Mapping[str, object], key: str, *, lo: int, hi: int, default: int | None = None) -> int:
    value = values.get(key, default)
    # Godot may send an integral JSON float for a SpinBox value.
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi or int(value) != value:
        raise ValueError(f'Choose a whole number from {lo} to {hi} for {key.replace("_", " ")}.')
    return int(value)


def order_desk(m: HarborMarket, owner: int, venue_id: int, editable: bool,
               fields: Mapping[str, object]) -> dict[str, object]:
    book = m.book
    venues = _venues(m, owner)
    current = next((v for v in venues if v.id == venue_id), None)
    if venue_id >= 0 and current is None:
        raise ValueError('This market is no longer reachable. Choose another market.')
    if current is None and venues:
        current = venues[0]
    action = fields.get('order_action', '')
    if action not in ('', 'place', 'cancel', 'fill'):
        raise ValueError('Unknown market order action.')
    if action and (not editable or current is None):
        raise ValueError('Place or cancel market orders at a reachable market during your turn.')
    if action and 'venue' in fields:
        _integer(fields, 'venue', lo=0, hi=max((v.id for v in venues), default=0))
    if action and venue_id < 0:
        raise ValueError('Select a specific market before placing or cancelling an order.')
    rules = m.game.scenario.rules

    def name(resource: int | None) -> str:
        return 'Food' if resource is None else rules.resources[resource].name

    venue = current.id if current is not None else -1
    own = current is not None and current.owner == owner
    notice = ''
    if action == 'place':
        side = fields.get('side')
        if side not in ('buy', 'sell'):
            raise ValueError('Choose a buy order or a sale offer.')
        selected = _integer(fields, 'city', lo=0, hi=2**31 - 1)
        resource = _integer(fields, 'resource', lo=-1, hi=len(rules.resources) - 1)
        quantity = _integer(fields, 'quantity', lo=1, hi=6, default=1)
        limit = _integer(fields, 'price', lo=1, hi=9999)
        duration = _integer(fields, 'duration', lo=1, hi=20, default=5)
        entry = post_listing(m, owner, venue, 'bid' if side == 'buy' else 'ask', selected,
                             None if resource < 0 else resource, quantity, limit, duration=duration)
        notice = (f'Posted your {"buy order" if side == "buy" else "sale offer"} for {name(entry.resource)} '
                  f'at {current.name if current else "the market"}.')
    elif action in ('cancel', 'fill'):
        identifier = _integer(fields, 'order_id', lo=1, hi=2**53 - 1)
        existing = next((x for x in book.listings if x.id == identifier and x.market == venue), None)
        if action == 'cancel':
            if existing is None or existing.owner != owner:
                raise ValueError('You have no open order with that number at this market.')
            cancel_listing(m, owner, identifier)
            notice = 'Cancelled. Your listed goods or reserved gold are available again.'
        else:
            if not own or owner not in book.merchants or existing is None or not sources_for_bid(m, existing):
                raise ValueError('No funded wholesale source can fill that bid at its current limit.')
            book.listings[book.listings.index(existing)] = replace(existing, stock_authorized=True)
            notice = 'Authorized the resale for the next harvest if the price and route still qualify.'

    rows: list[dict[str, object]] = []
    choices: list[dict[str, object]] = []
    due = 0
    commission = 0
    if current is not None:
        receiving = m.cities.get(_integer(fields, 'city', lo=-1, hi=2**31 - 1, default=-1))
        if receiving is None or receiving.owner != owner:
            receiving = next(iter(m.city_lists.get(owner, ())), None)
        for entry in sorted((x for x in book.listings if x.market == venue and x.market_owner == current.owner),
                            key=lambda x: (x.owner != owner, x.side, x.id)):
            trader = _name(m, entry.owner)
            mine = entry.owner == owner
            bid = entry.side == 'bid'
            rate = entry.host_fee
            due += rate
            city = m.cities.get(entry.city)
            what = name(entry.resource)
            price = 'maximum delivered' if bid else 'minimum gross ask'
            detail = (f'{price.capitalize()} {entry.limit} gold for {entry.quantity} {what}. '
                      f'{"Deliver to" if bid else "Supply from"} {city.name if city else "former city"}. '
                      f'{rate} gold per funded turn in listing fees. Open through turn {entry.expires}.')
            if entry.seek_hub:
                detail += ' An unmatched listing can move to a larger merchant market.'
            if not entry.funded_bid:
                detail += ' This bid can only clear when the buyer has enough gold here.'
            if not bid and not mine and receiving is not None and entry.origin is not None:
                cargo = Cargo(owner, receiving.id, venue, current.owner, entry.owner, entry.origin,
                              entry.city if entry.resource is None else None, entry.resource, entry.quantity, introduced=True)
                with _release(m, entry):
                    preview = m.evaluate(cargo, 0, posted_price=entry.limit)
                if preview:
                    p = preview.price
                    detail += (f' Delivered to {receiving.name} for {p.buyer_cost} gold, including '
                               f'{p.freight} freight and {p.buyer_commission} buyer commission. '
                               f'The seller receives {p.seller_gold} gold.')
            fillable = editable and own and bid and not mine and current.owner in book.merchants and not entry.stock_authorized
            sources = sources_for_bid(m, entry) if fillable else []
            if entry.stock_authorized:
                detail += ' Wholesale resale authorized for the next harvest.'
            if sources:
                delivered, source = sources[0]
                cargo = source.shipment.cargo if isinstance(source, Procurement) else source.cargo
                p = source.shipment.price if isinstance(source, Procurement) else source.price
                detail += (f' Wholesale from {m.cities[cargo.market].name} for {p.buyer_cost} gold '
                           f'with delivery to this market. Customer pays {delivered} gold at this market.')
            rows.append(dict(id=entry.id, mine=mine, cancellable=mine and editable, kind='listing',
                             fillable=bool(sources),
                             label=f'{"Buy" if bid else "Sell"} · {what} ×{entry.quantity} · {entry.limit} gold · {trader}',
                             detail=detail, trader=trader, side='buy' if bid else 'sell', resource=entry.resource,
                             quantity=entry.quantity, price=entry.limit, expires=entry.expires))
        for lease in book.leases:
            o, fee = lease.cargo, lease.commission
            if o.market != venue or o.market_owner != current.owner:
                continue
            rate = fee.rate if fee else 0
            commission += rate
            rows.append(dict(id=-1, mine=owner in (o.seller, o.buyer), cancellable=False, kind='contract',
                             label=f'Active trade · {name(o.resource)} · {_name(m, o.seller)} → {_name(m, o.buyer)}',
                             detail=f'{gold_rate(rate)} gold per turn to the operator’s treasury. '
                                    f'Lease expires on turn {lease.expires}.', expires=lease.expires))
        further_fees = [v.commission for v in book.vendor_leases] + [lot.commission for lot in book.warehouse]
        commission += sum(fee.rate for fee in further_fees if fee and (fee.market, fee.operator) == (venue, current.owner))
        for agreement in book.food_agreements:
            o, p = agreement.cargo, agreement.price
            if o.market != venue or o.market_owner != current.owner:
                continue
            rows.append(dict(id=-1, mine=owner in (o.seller, o.buyer), cancellable=False, kind='contract',
                             label=f'Food agreement · {_name(m, o.seller)} → {_name(m, o.buyer)}',
                             detail=f'{o.quantity} food for {p.buyer_cost} gold per delivery until turn {agreement.expires}. '
                                    f'Treasury commission {gold_rate(p.seller_rate + p.buyer_rate)} per delivery.',
                             expires=agreement.expires))
        for contract in book.hosting_contracts:
            o = contract.cargo
            if o.market != venue or o.market_owner != current.owner:
                continue
            due += 1
            seller, buyer = _name(m, o.seller), _name(m, o.buyer)
            rows.append(dict(id=-1, mine=owner in (o.seller, o.buyer), cancellable=False, kind='contract',
                             label=f'Active trade · {name(o.resource)} · {seller} → {buyer}',
                             detail=f'{_name(m, contract.payer)} pays the host 1 gold per active turn. '
                                    f'Lease expires on turn {contract.expires}.', expires=contract.expires))
        for side in ('bid', 'ask'):
            for lot in listing_choices(m, owner, venue, side):
                site, good = m.cities[lot.city], name(lot.resource)
                choices.append(dict(side='buy' if side == 'bid' else 'sell', city=site.id, city_name=site.name,
                                    resource=-1 if lot.resource is None else lot.resource, good=good, quantity=lot.quantity,
                                    suggested_price=lot.suggested_limit, minimum=lot.minimum,
                                    label=f'{good} ×{lot.quantity} · {site.name}'))
    earned = book.hosting_income.get((venue, current.owner, m.game.turn), 0) if current else 0
    treasury = book.commission_turns.get((venue, current.owner, m.game.turn), 0) if current else 0
    new_rate = m.commission(current.owner, owner if not own else None) if current else 0
    status = ('Set a maximum delivered bid or a minimum gross ask. '
              f'Agreements last {AGREEMENT_TURNS} turns. A home listing can move to a larger merchant market.' if current else
              'Build a Marketplace or connect a city to a trading partner’s market.')
    return dict(enabled=True, editable=editable, venue=venue, venue_name=current.name if current else '',
                venues=[dict(id=v.id, name=v.name, owned=v.owner == owner, balance=book.balance(owner, v.id),
                             capacity=m.venue_capacity(v))
                        for v in venues], sites=[dict(id=c.id, name=c.name) for c in m.city_lists.get(owner, ())],
                can_post=editable and current is not None, owned=own, balance=book.balance(owner, venue),
                available=book.available(owner, venue), ask_fee=0 if own else ASK_FEE, bid_fee=0 if own else BID_FEE,
                terms=dict(buy=('Reserve the maximum delivered price here for up to five harvests. '
                                + ('Your own listing is free.' if own else 'Listing fee 1 gold per open turn.')),
                           sell=('Your gross ask covers seller freight, local costs and seller commission. '
                                 + ('Posting at home is free.' if own else 'Listing fee 2 gold per funded turn.'))),
                hosting_rate=due, hosting_collected=earned, turn=m.game.turn, duration=5, choices=choices, rows=rows,
                commission_rate=gold_rate(commission), commission_collected=gold_rate(treasury),
                new_commission=gold_rate(new_rate),
                notice=notice, status=status)
