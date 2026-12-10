"""Transferable supply purchased at one market and sold through a merchant's own market."""

from dataclasses import dataclass

from . import harbor_commissions
from .harbor_order_book import _release, _settle, listing_choices
from .harbor_trade import HarborMarket, Shipment, point
from .harbor_trade_state import LOCAL_LISTING_TURNS, Cargo, StandingListing, WarehouseLot


@dataclass(frozen=True)
class Procurement:
    shipment: Shipment
    listing: int | None


def _lot(m: HarborMarket, q: Procurement, identifier: int) -> WarehouseLot:
    return WarehouseLot(identifier, q.shipment.cargo, q.shipment.price,
                        m.game.turn, m.game.turn + LOCAL_LISTING_TURNS)


def procure_options(m: HarborMarket, owner: int, home: int, *,
                    bid: StandingListing | None = None) -> list[Procurement]:
    venue = m.markets.get(home)
    if owner not in m.book.merchants or venue is None or venue.owner != owner:
        return []
    m._ensure_stock()
    options = []
    customer = bid.owner if bid is not None else -1
    for upstream in m.markets.values():
        if upstream.owner in (owner, customer) or not m.routes.can_deal(owner, upstream.owner):
            continue
        if m.routes.delivery(owner, point(upstream), point(venue)) is None:
            continue
        offers = [r for r in m.book.listings if r.market == upstream.id and r.side == 'ask'
                  and r.owner not in (owner, customer) and r.origin is not None]
        for ask in offers:
            if bid is not None and (ask.resource, ask.quantity) != (bid.resource, bid.quantity):
                continue
            with _release(m, ask):
                source = ask.city if ask.resource is None else None
                assert ask.origin is not None
                c = Cargo(owner, home, upstream.id, upstream.owner, ask.owner, ask.origin, source,
                          ask.resource, ask.quantity, introduced=True)
                shipment = m.evaluate(c, 0, posted_price=ask.limit, wholesale=True)
                if shipment is not None:
                    options.append(Procurement(shipment, ask.id))
        # A local supplier may quote directly to a visiting merchant. A human
        # supplier must have published an offer to give that authorization.
        if m.game.is_human_controlled(m.game.players[upstream.owner]):
            continue
        for lot in listing_choices(m, upstream.owner, upstream.id, 'ask'):
            if lot.origin is None or (bid is not None and (lot.resource, lot.quantity) != (bid.resource, bid.quantity)):
                continue
            source = lot.city if lot.resource is None else None
            c = Cargo(owner, home, upstream.id, upstream.owner, upstream.owner, lot.origin, source, lot.resource, lot.quantity)
            shipment = m.evaluate(c, 0, posted_price=lot.suggested_limit, wholesale=True)
            if shipment is not None:
                options.append(Procurement(shipment, None))
    return sorted(options, key=lambda offer: offer.shipment.rank())


def _store(m: HarborMarket, quote: Procurement) -> WarehouseLot:
    q, book = quote.shipment, m.book
    c = q.cargo
    if not m.funded(q):
        raise ValueError(f'You need {q.price.buyer_cost} gold in your account at {m.markets[c.market].name}.')
    m.begin_trading(c.destination)
    if quote.listing is not None:
        ask = next(row for row in book.listings if row.id == quote.listing)
        book.listings.remove(ask)
    m.pay_shipment(q)
    m.record_shipment(q)
    lot = _lot(m, quote, book.next_warehouse_id)
    book.next_warehouse_id += 1
    if c.resource is None:
        assert c.source_city is not None
        m.cities[c.source_city].food_stored -= c.quantity
        harbor_commissions.spot_commission(m.game, c, q.price)
    book.warehouse.append(lot)
    m.refresh_leases()
    return lot


def buy_stock(m: HarborMarket, owner: int, home: int, quote: Procurement) -> WarehouseLot:
    if quote not in procure_options(m, owner, home):
        raise ValueError('This wholesale price, route or supply changed.')
    return _store(m, quote)


def _retail_quote(m: HarborMarket, bid: StandingListing, lot: WarehouseLot) -> Shipment | None:
    c = Cargo(bid.owner, bid.city, bid.market, bid.market_owner, lot.cargo.buyer, point(m.markets[bid.market]),
              None, bid.resource, bid.quantity, introduced=True, warehouse=lot.id)
    q = m.evaluate(c, bid.limit)
    if q is None:
        return None
    if q.price.buyer_cost > bid.limit:
        gross = bid.limit - q.price.freight - q.price.buyer_commission
        q = m.evaluate(c, bid.limit, posted_price=gross)
    return q if q is not None and q.price.buyer_cost <= bid.limit and m.funded(q) else None


def sources_for_bid(m: HarborMarket, bid: StandingListing, *, shop: bool = True) -> list[tuple[int, WarehouseLot | Procurement]]:
    if (bid.side != 'bid' or bid not in m.book.listings or bid.market not in m.markets
            or bid.market_owner not in m.book.merchants or bid.market_owner == bid.owner):
        return []
    with _release(m, bid):
        city = m.cities.get(bid.city)
        if (city is None or city.owner != bid.owner or m.game.turn > bid.expires
                or (bid.resource is not None and m.network(bid.owner).resources_available(city).get(bid.resource))
                or (bid.resource is None and m.food_wanted(city)[0] < bid.quantity)):
            return []
        sources: list[tuple[int, WarehouseLot | Procurement]] = []
        for lot in m.book.warehouse:
            if (lot.resource, lot.cargo.quantity, lot.cargo.destination) != (bid.resource, bid.quantity, bid.market):
                continue
            q = _retail_quote(m, bid, lot)
            if q is not None:
                sources.append((q.price.buyer_cost, lot))
        if sources or not shop:
            return sorted(sources, key=lambda offer: offer[0])
        for purchase in procure_options(m, bid.market_owner, bid.market, bid=bid):
            if not m.funded(purchase.shipment):
                continue
            hypothetical = _lot(m, purchase, -1)
            m.book.warehouse.append(hypothetical)
            try:
                q = _retail_quote(m, bid, hypothetical)
            finally:
                m.book.warehouse.remove(hypothetical)
            if q is not None:
                sources.append((q.price.buyer_cost, purchase))
        return sorted(sources, key=lambda offer: offer[0])


def fulfill_bid(m: HarborMarket, bid: StandingListing) -> bool:
    sources = sources_for_bid(m, bid)
    if not sources:
        return False
    source = sources[0][1]
    with _release(m, bid):
        lot = _store(m, source) if isinstance(source, Procurement) else source
        shipment = _retail_quote(m, bid, lot)
        assert shipment is not None  # The identical two charges were checked before the wholesale purchase.
    _settle(m, shipment, bid)
    return True
