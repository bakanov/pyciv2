"""Sell delivered surplus to visiting merchants. Grain is physical and leases reserve a deposit."""
from dataclasses import dataclass
from typing import TYPE_CHECKING

from . import harbor_commissions
from .harbor_trade_state import MarketAccount, VendorLease, VendorOrder
from .harbor_trade_state import ResourceCommission
from .trade_calculator import AGREEMENT_TURNS, Freight, commission_gold, vendor_offer

if TYPE_CHECKING:
    from .harbor_trade import HarborMarket


@dataclass(frozen=True)
class VendorBid:
    order: VendorOrder
    proceeds: int
    fee: int
    freight: Freight
    transport_cost: int
    handling: int
    corruption_cost: int
    quoted_turn: int
    stock_at_quote: int
    rate: int
    commission: int


def vendor_route(desk: 'HarborMarket', order: VendorOrder) -> Freight | None:
    venue = desk.markets.get(order.market)
    if venue is None or venue.owner != order.market_owner or not desk.routes.can_deal(order.seller, venue.owner):
        return None
    if order.resource is None:
        source = desk.cities.get(order.source_city if order.source_city is not None else -1)
        if source is None or (source.x, source.y) != order.origin or source.owner != order.seller:
            return None
        if (order.origin not in desk.routes.ports
                and desk.book.merchants.isdisjoint((order.seller, venue.owner))):
            return None
    return desk.routes.delivery(order.seller, order.origin, (venue.x, venue.y))


def vendor_bids(desk: 'HarborMarket', seller: int, venue: int | None = None) -> list[VendorBid]:
    if seller not in desk.city_lists or desk.game.players[seller].defeated:
        return []
    venues = desk.markets.values() if venue is None else [desk.markets[venue]] if venue in desk.markets else []
    result = []
    for city in venues:
        if not desk.routes.can_deal(seller, city.owner):
            continue
        def append(order: VendorOrder, benchmark: int, stock: int) -> None:
            freight = vendor_route(desk, order)
            if freight is None:
                return
            costs = desk.selling_costs(city, seller, freight)
            turns = AGREEMENT_TURNS if order.resource is not None else 1
            gross = max(1, 85 * benchmark // 100)
            net = vendor_offer(benchmark, costs, turns)
            if net:
                result.append(VendorBid(order, net, costs.listing_fee, freight, costs.freight,
                                        costs.handling, costs.loss(gross), desk.game.turn, stock,
                                        costs.commission_rate, commission_gold(costs.commission_rate, turns)))
        for resource, deposits in desk._deposit_stock(seller).items():
            for d in deposits:
                if desk._remaining(d) > 1:
                    append(VendorOrder(seller, city.id, city.owner, d.point, None, resource, 1),
                           desk.benchmarks[resource], desk._remaining(d))
        for source in desk.city_lists[seller]:
            # Stock in the granary is deliverable now. Protect food needed to
            # avoid starvation at the coming harvest, even at a population cap.
            held = sum(r.quantity for r in desk.book.listings if r.side == 'ask' and r.resource is None
                       and (r.owner, r.city) == (seller, source.id))
            ready = source.food_stored + min(0, desk.food(source).surplus) - held
            for qty in range(1, min(6, ready) + 1):
                append(VendorOrder(seller, city.id, city.owner, (source.x, source.y), source.id, None, qty),
                       2 * qty, source.food_stored)
    return sorted(result, key=lambda bid: (-bid.proceeds, bid.freight.weight, bid.order.market, bid.order.origin))


def sell_to_vendor(desk: 'HarborMarket', bid: VendorBid) -> None:
    from .harbor_trade import LEASE_TURNS
    o = bid.order
    if bid not in desk.vendor_bids(o.seller, venue=o.market):
        raise ValueError('This merchant bid or its supply has changed.')
    start = desk.game.turn + int(not desk.during_round)
    if o.resource is not None:
        deposit = next((d for d in desk._deposit_stock(o.seller).get(o.resource, ())
                        if d.point == o.origin and desk._remaining(d) > 1), None)
        if deposit is None:
            raise ValueError('That surplus deposit is no longer available.')
        desk._reserve_export(deposit)
        fee = (ResourceCommission(o.market, o.market_owner, o.market_owner, o.seller, bid.rate, 0, start)
               if bid.rate else None)
        desk.book.vendor_leases.append(VendorLease(o, start + LEASE_TURNS, harbor_commissions.accrue(desk.game, fee)))
        good = desk.game.scenario.rules.resources[o.resource].name
    else:
        assert o.source_city is not None
        desk.cities[o.source_city].food_stored -= o.quantity
        if bid.rate:
            harbor_commissions.credit_treasury(desk.game, o.market, o.market_owner, bid.rate)
            desk.book.refund(o.seller, o.market, 4 * bid.commission - bid.rate)
        good = f'{o.quantity} stored food'
    desk.book.sale(o.seller, o.market, bid.proceeds, vendor=True)
    if bid.fee:
        desk.book.service_fee(o.market_owner, o.market, bid.fee)
        desk.book.receipts[o.market_owner] = desk.book.receipts.get(o.market_owner, 0) + bid.fee
    record = desk.book.accounts.setdefault((o.market, o.market_owner), MarketAccount())
    record.shipments += 1
    record.foreign_buyers += 1
    record.foreign_fees += bid.fee
    record.delivered_gold += (bid.proceeds + bid.fee + bid.transport_cost + bid.corruption_cost
                              + bid.handling + bid.commission)
    if o.resource is not None:
        record.leases += 1
    else:
        record.food += o.quantity
    desk.book.record(desk.game.turn, {o.seller, o.market_owner},
                     f'{good} sold to visiting merchants · {bid.proceeds} gold in {desk.markets[o.market].name}')
