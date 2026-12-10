"""Saved holdings and orders for city markets."""

from dataclasses import dataclass, field
from collections.abc import Callable
from .trade_calculator import AGREEMENT_TURNS, COMMISSION_UNIT, CargoPrice

type Point = tuple[int, int]

ASK_FEE = 2
BID_FEE = 1
MATCH_FEE = 1
LOCAL_LISTING_TURNS = 5


@dataclass(frozen=True)
class Cargo:
    buyer: int
    destination: int
    market: int
    market_owner: int
    seller: int | None
    origin: Point
    source_city: int | None
    resource: int | None
    quantity: int
    entry_port: int | None = None
    brokered: bool = False
    introduced: bool = False
    warehouse: int | None = None


@dataclass(frozen=True)
class StandingListing:
    id: int
    owner: int
    market: int
    market_owner: int
    side: str
    city: int
    resource: int | None
    quantity: int
    limit: int
    created: int
    expires: int
    origin: Point | None = None
    seek_hub: bool = False
    stock_authorized: bool = False
    funded_bid: bool = True
    automated: bool = False

    @property
    def host_fee(self) -> int:
        return 0 if self.owner == self.market_owner else ASK_FEE if self.side == 'ask' else BID_FEE

    @property
    def hold(self) -> int:
        return self.limit + self.host_fee if self.side == 'bid' and self.funded_bid else 0


@dataclass(frozen=True)
class HostingContract:
    """Local service fees on matches signed before treasury commissions."""

    cargo: Cargo
    payer: int
    started: int
    expires: int


@dataclass(frozen=True)
class MarketNotice:
    id: int
    turn: int
    market: int
    market_owner: int
    recipients: frozenset[int]
    kind: str
    message: str
    amount: int = 0
    payer: int | None = None


@dataclass(frozen=True)
class PurchaseAdvice:
    id: int
    turn: int
    key: str
    market: int
    destination: int
    page: str
    quote: str
    cost: int
    message: str
    detail: str


@dataclass(frozen=True)
class ResourceCommission:
    market: int
    operator: int
    buyer: int
    seller: int | None
    sold_rate: int
    bought_rate: int
    start: int
    paid_turns: int = 0

    @property
    def rate(self) -> int:
        return self.sold_rate + self.bought_rate


@dataclass(frozen=True)
class ResourceLease:
    cargo: Cargo
    expires: int
    commission: ResourceCommission | None = None


@dataclass(frozen=True)
class FoodAgreement:
    cargo: Cargo
    price: CargoPrice
    expires: int


@dataclass(frozen=True)
class FoodOrder:
    cargo: Cargo
    sponsor: int
    price_limit: int
    wholesale_limit: int = 0


@dataclass(frozen=True)
class VendorOrder:
    seller: int
    market: int
    market_owner: int
    origin: Point
    source_city: int | None
    resource: int | None
    quantity: int


@dataclass(frozen=True)
class VendorLease:
    order: VendorOrder
    expires: int
    commission: ResourceCommission | None = None


@dataclass(frozen=True)
class WarehouseLot:
    id: int
    # Wholesale buyer is the charter holder and destination is the home market.
    cargo: Cargo
    price: CargoPrice
    acquired: int
    sell_by: int
    sold_until: int | None = None
    commission: ResourceCommission | None = None

    @property
    def resource(self) -> int | None:
        return self.cargo.resource


@dataclass
class TraderWallet:
    """One civilization's restricted trading balance at one market."""
    sales_gold: int = 0
    purchase_gold: int = 0
    fee_gold: int = 0
    sales: int = 0
    purchases: int = 0
    vendor_sales: int = 0
    vendor_purchases: int = 0
    hosting_paid: int = 0
    loan_gold: int = 0
    refund_quarters: int = 0
    treasury_gold: int = 0

    @property
    def balance(self) -> int:
        return (self.sales_gold + self.fee_gold + self.loan_gold + self.treasury_gold + self.refund_quarters // COMMISSION_UNIT
                - self.purchase_gold - self.hosting_paid)

    def valid(self) -> bool:
        return (min(self.balance, self.purchase_gold, self.sales_gold, self.fee_gold, self.sales, self.purchases,
                    self.vendor_sales, self.vendor_purchases, self.hosting_paid, self.loan_gold,
                    self.refund_quarters, self.treasury_gold) >= 0
                and self.vendor_sales <= self.sales and self.vendor_purchases <= self.purchases
                and (self.sales_gold > 0) == (self.sales > 0))


@dataclass(frozen=True)
class MarketEntry:
    turn: int
    parties: frozenset[int]
    message: str


@dataclass
class MarketAccount:
    """Receipts from completed shipments at one city under one government."""
    shipments: int = 0
    foreign_buyers: int = 0
    delivered_gold: int = 0
    foreign_fees: int = 0
    waived_fees: int = 0
    resales: int = 0
    resale_margin: int = 0
    leases: int = 0
    food: int = 0
    hosting_fees: int = 0

    def valid(self) -> bool:
        return (min(self.shipments, self.foreign_buyers, self.delivered_gold, self.foreign_fees,
                    self.waived_fees, self.resales, self.resale_margin, self.leases, self.food, self.hosting_fees) >= 0
                and self.resales <= self.foreign_buyers <= self.shipments and self.leases <= self.shipments
                and self.shipments - self.leases <= self.food <= 6 * (self.shipments - self.leases))


@dataclass(frozen=True)
class MarketDesignation:
    city: int
    locked: bool = False


@dataclass
class HarborTrade:
    merchants: frozenset[int]
    leases: list[ResourceLease] = field(default_factory=list)
    orders: list[FoodOrder] = field(default_factory=list)
    entries: list[MarketEntry] = field(default_factory=list)
    receipts: dict[int, int] = field(default_factory=dict)
    margins: dict[int, int] = field(default_factory=dict)
    accounts: dict[tuple[int, int], MarketAccount] = field(default_factory=dict)
    wallets: dict[tuple[int, int], TraderWallet] = field(default_factory=dict)
    vendor_leases: list[VendorLease] = field(default_factory=list)
    listings: list[StandingListing] = field(default_factory=list)
    hosting_contracts: list[HostingContract] = field(default_factory=list)
    market_events: list[MarketNotice] = field(default_factory=list)
    hosting_income: dict[tuple[int, int, int], int] = field(default_factory=dict)
    next_listing_id: int = 1
    next_event_id: int = 1
    notice_read_id: int = 0
    last_listing_round: int = -1
    commission_turns: dict[tuple[int, int, int], int] = field(default_factory=dict)
    treasury_commissions: dict[int, int] = field(default_factory=dict)
    warehouse: list[WarehouseLot] = field(default_factory=list)
    next_warehouse_id: int = 1
    food_agreements: list[FoodAgreement] = field(default_factory=list)
    purchase_advice: list[PurchaseAdvice] = field(default_factory=list)
    designations: dict[tuple[int, int], MarketDesignation] = field(default_factory=dict)
    # Older saves recorded only national totals. Never assign those to a present-day venue.
    accounts_since: int | None = None
    # Rebuild resource entitlements on load and before the next economic round.
    stock: dict[tuple[int, int], dict[int, int]] = field(default_factory=dict, init=False)
    food: dict[tuple[int, int], int] = field(default_factory=dict, init=False)
    layout_signature: tuple[object, ...] | None = field(default=None, init=False, compare=False, repr=False)
    food_turn: int = field(default=-1, init=False)

    def balance(self, owner: int, market: int) -> int:
        wallet = self.wallets.get((owner, market))
        return 0 if wallet is None else wallet.balance

    def opened(self, owner: int, market: int) -> bool:
        wallet = self.wallets.get((owner, market))
        return wallet is not None and (wallet.sales > 0 or wallet.loan_gold > 0 or wallet.treasury_gold > 0)

    def lend(self, owner: int, market: int, principal: int) -> None:
        if principal < 1:
            raise ValueError('A market loan must have a positive principal.')
        self.wallets.setdefault((owner, market), TraderWallet()).loan_gold += principal

    def refund(self, owner: int, market: int, quarters: int) -> None:
        if quarters < 0:
            raise ValueError('Invalid commission refund.')
        self.wallets.setdefault((owner, market), TraderWallet()).refund_quarters += quarters

    def held(self, owner: int, market: int) -> int:
        return sum(row.hold for row in self.listings if (row.owner, row.market) == (owner, market)) + sum((o.price_limit if o.cargo.buyer == owner else 0)
                   + (o.wholesale_limit if o.cargo.brokered and o.cargo.market_owner == owner else 0)
                   for o in self.orders if o.cargo.market == market)

    def available(self, owner: int, market: int) -> int:
        if not self.opened(owner, market):
            return 0
        return max(0, self.balance(owner, market) - self.held(owner, market))

    def pay(self, owner: int, market: int, amount: int, *, vendor: bool = False) -> None:
        if amount < 0 or not self.opened(owner, market) or self.available(owner, market) < amount:
            raise ValueError('Insufficient trading gold at this market.')
        wallet = self.wallets[owner, market]
        wallet.purchase_gold += amount
        wallet.purchases += 1
        wallet.vendor_purchases += int(vendor)

    def sale(self, owner: int, market: int, amount: int, *, vendor: bool = False) -> None:
        if amount <= 0:
            raise ValueError('Invalid sale proceeds.')
        wallet = self.wallets.setdefault((owner, market), TraderWallet())
        wallet.sales_gold += amount
        wallet.sales += 1
        wallet.vendor_sales += int(vendor)

    def service_fee(self, owner: int, market: int, amount: int) -> None:
        if amount < 0:
            raise ValueError('Invalid market service fee.')
        self.wallets.setdefault((owner, market), TraderWallet()).fee_gold += amount

    def record(self, turn: int, parties: set[int], message: str) -> None:
        self.entries.append(MarketEntry(turn, frozenset(parties), message))
        del self.entries[:-100]

    def food_delta(self, city: int, owner: int, turn: int) -> int:
        return self.food.get((city, owner), 0) if turn == self.food_turn else 0

    def validate(self, players: int, resources: int, *, allow_legacy_fee_holds: bool = False) -> None:
        def valid_owner(owner: int) -> bool:
            return 0 < owner < players

        def valid_cargo(cargo: Cargo) -> bool:
            return (valid_owner(cargo.buyer) and valid_owner(cargo.market_owner)
                    and (cargo.seller is None or valid_owner(cargo.seller))
                    and min(cargo.market, cargo.destination) >= 0 and 1 <= cargo.quantity <= 6
                    and (cargo.warehouse is None or cargo.warehouse > 0)
                    and (cargo.resource is None or 0 <= cargo.resource < resources)
                    and (cargo.seller is not None or cargo.entry_port is not None))

        holds: dict[tuple[int, int], int] = {}
        for order in self.orders:
            c = order.cargo
            key = c.buyer, c.market
            if order.price_limit:
                holds[key] = holds.get(key, 0) + order.price_limit
            if c.brokered and order.wholesale_limit:
                key = c.market_owner, c.market
                holds[key] = holds.get(key, 0) + order.wholesale_limit

        for row in self.listings:
            key = row.owner, row.market
            if row.hold:
                holds[key] = holds.get(key, 0) + row.hold
        by_venue: dict[tuple[int,int], int] = {}
        for (market, owner, _turn), amount in self.hosting_income.items():
            by_venue[market,owner] = by_venue.get((market,owner), 0) + amount
        if (sum(by_venue.values()) != sum(w.hosting_paid for w in self.wallets.values())
                or by_venue != {k: a.hosting_fees for k, a in self.accounts.items() if a.hosting_fees}
                or any(self.wallets.get((owner, market), TraderWallet()).fee_gold < earned
                       for (market, owner), earned in by_venue.items())):
            raise ValueError('Hosting income does not reconcile with the market accounts')
        if (min(self.next_listing_id, self.next_event_id) <= 0 or self.last_listing_round < -1
                or not 0 <= self.notice_read_id < self.next_event_id
                or len({row.key for row in self.purchase_advice}) != len(self.purchase_advice)
                or len({row.id for row in self.market_events} | {row.id for row in self.purchase_advice})
                != len(self.market_events) + len(self.purchase_advice)
                or any(not 0 < row.id < self.next_event_id or min(row.turn, row.market, row.destination, row.cost) < 0
                       or row.page not in ('shop', 'food') or not row.key or len(row.quote) != 32
                       for row in self.purchase_advice)
                or len({o.id for o in self.listings}) != len(self.listings)
                or len({(o.owner, o.market, o.side, o.city, o.resource) for o in self.listings}) != len(self.listings)
                or any(not 0 < o.id < self.next_listing_id or not valid_owner(o.owner) or not valid_owner(o.market_owner)
                       or min(o.city, o.market, o.created) < 0 or not 1 <= o.expires-o.created <= 20
                       or o.side not in ('bid', 'ask') or not 1 <= o.limit <= 9999 or not 1 <= o.quantity <= 6
                       or (o.resource is not None and (not 0 <= o.resource < resources or o.quantity != 1))
                       or (o.side == 'ask') != (o.origin is not None) for o in self.listings)
                or any(o.seek_hub and o.owner != o.market_owner for o in self.listings)
                or any(o.stock_authorized and (o.market_owner not in self.merchants or o.side != 'bid'
                                               or o.owner == o.market_owner) for o in self.listings)
                or any(not o.funded_bid and o.side != 'bid' for o in self.listings)
                or len({o.origin for o in self.listings if o.side == 'ask' and o.resource is not None})
                != sum(o.side == 'ask' and o.resource is not None for o in self.listings)
                or len({c.cargo for c in self.hosting_contracts}) != len(self.hosting_contracts)
                or any(not valid_cargo(c.cargo) or c.cargo.resource is None or c.cargo.seller is None
                       or c.payer != (c.cargo.buyer if c.cargo.buyer != c.cargo.market_owner else c.cargo.seller)
                       or c.payer == c.cargo.market_owner or not 0 <= c.started < c.expires for c in self.hosting_contracts)
                or [e.id for e in self.market_events] != sorted({e.id for e in self.market_events})
                or any(not 0 < e.id < self.next_event_id or min(e.market, e.turn, e.amount) < 0
                       or not valid_owner(e.market_owner) or not e.recipients or not all(map(valid_owner, e.recipients))
                       or e.kind not in ('posted','filled','hosting_fee','expired','cancelled','contract_ended','moved')
                       or (e.kind == 'hosting_fee') != (e.amount > 0) or (e.amount > 0) != (e.payer is not None)
                       or (e.payer is not None and (not valid_owner(e.payer) or e.payer == e.market_owner))
                       for e in self.market_events)
                or any(min(market, turn) < 0 or not valid_owner(owner) or amount <= 0
                       for (market, owner, turn), amount in self.hosting_income.items())):
            raise ValueError('Invalid standing market orders or hosting ledger')
        if (any(not valid_owner(owner) for owner in self.merchants)
                or any(owner not in self.merchants or continent < -1 or designation.city < 0
                       for (owner, continent), designation in self.designations.items())
                or any(lease.expires <= 0 or lease.cargo.resource is None or lease.cargo.quantity != 1
                       or not valid_cargo(lease.cargo) for lease in self.leases)
                or any(min(order.price_limit, order.wholesale_limit) < 0 or not valid_owner(order.sponsor)
                       or order.cargo.resource is not None or not valid_cargo(order.cargo) for order in self.orders)
                or any(amount > self.balance(owner, city) or (not allow_legacy_fee_holds and not self.opened(owner, city))
                       for (owner, city), amount in holds.items())
                or len({o.cargo for o in self.orders}) != len(self.orders)
                or any((not o.cargo.brokered and o.wholesale_limit != 0)
                       or o.sponsor not in (o.cargo.buyer, o.cargo.seller, o.cargo.market_owner) for o in self.orders)
                or any(not valid_owner(owner) or city < 0 or not wallet.valid()
                       or (wallet.treasury_gold > 0 and owner not in self.merchants)
                       for (owner, city), wallet in self.wallets.items())
                or any(lease.expires <= 0 or not valid_owner(lease.order.seller)
                       or not valid_owner(lease.order.market_owner) or lease.order.market < 0
                       or lease.order.resource is None or not 0 <= lease.order.resource < resources
                       or lease.order.quantity != 1 for lease in self.vendor_leases)
                or (self.accounts_since is not None and self.accounts_since < 0)
                or any(city < 0 or not valid_owner(owner) or not record.valid()
                       for (city, owner), record in self.accounts.items())
                or any(not valid_owner(owner) or amount < 0
                       for totals in (self.receipts, self.margins) for owner, amount in totals.items())):
            raise ValueError('Invalid harbor trade ledger')
        self._validate_agreements(valid_owner, valid_cargo)

    def _validate_agreements(self, valid_owner: Callable[[int], bool], valid_cargo: Callable[[Cargo], bool]) -> None:
        accrued: dict[int, int] = {}
        for (market, owner, turn), quarters in self.commission_turns.items():
            if not valid_owner(owner) or min(market, turn) < 0 or quarters <= 0:
                raise ValueError('Invalid treasury commission receipt')
            accrued[owner] = accrued.get(owner, 0) + quarters
        if accrued != self.treasury_commissions:
            raise ValueError('Treasury commissions do not reconcile')

        def valid_fee(fee: ResourceCommission | None, market: int, owner: int, buyer: int,
                      seller: int | None, end: int) -> bool:
            return fee is None or (
                (fee.market, fee.operator, fee.buyer, fee.seller) == (market, owner, buyer, seller)
                and owner in self.merchants and 0 <= fee.sold_rate <= 3 and 0 <= fee.bought_rate <= 3
                and 0 < fee.rate and end == fee.start + AGREEMENT_TURNS
                and fee.start >= 0 and 0 <= fee.paid_turns <= AGREEMENT_TURNS
                and (fee.sold_rate == 0 or (seller is not None and seller != owner))
                and (fee.bought_rate == 0 or buyer != owner))

        def valid_price(price: CargoPrice, turns: int) -> bool:
            return (min(price.buyer_cost, price.seller_gold, price.market_fee, price.freight, price.handling,
                        price.corruption, price.seller_freight, price.seller_rate, price.buyer_rate) >= 0
                    and price.seller_rate <= 3 and price.buyer_rate <= 3
                    and price.seller_commission == (price.seller_rate * turns + COMMISSION_UNIT - 1) // COMMISSION_UNIT
                    and price.buyer_commission == (price.buyer_rate * turns + COMMISSION_UNIT - 1) // COMMISSION_UNIT)

        ids = {w.id for w in self.warehouse}
        active = {l.cargo.warehouse: l for l in self.leases if l.cargo.warehouse is not None}
        if (self.next_warehouse_id <= 0 or len(ids) != len(self.warehouse) or not active.keys() <= ids
                or len(active) != sum(l.cargo.warehouse is not None for l in self.leases)
                or any(not valid_cargo(w.cargo) or w.cargo.buyer not in self.merchants or w.cargo.seller is None
                       or w.cargo.buyer in (w.cargo.seller, w.cargo.market_owner) or w.cargo.warehouse is not None
                       or not 0 < w.id < self.next_warehouse_id or not 0 <= w.acquired < w.sell_by
                       or not valid_price(w.price, 1 if w.resource is None else AGREEMENT_TURNS)
                       or (w.sold_until is None) != (w.id not in active)
                       or (w.sold_until is not None and (w.sold_until != active[w.id].expires
                           or active[w.id].cargo.resource != w.resource or active[w.id].cargo.market != w.cargo.destination))
                       or (w.sold_until is None and w.commission is not None)
                       or (w.sold_until is not None and not valid_fee(
                           w.commission, w.cargo.market, w.cargo.market_owner, w.cargo.buyer, w.cargo.seller, w.sold_until))
                       for w in self.warehouse)
                or len({w.cargo.origin for w in self.warehouse if w.resource is not None})
                != sum(w.resource is not None for w in self.warehouse)
                or any(not valid_fee(o.commission, o.cargo.market, o.cargo.market_owner, o.cargo.buyer, o.cargo.seller, o.expires)
                       for o in self.leases)
                or any(not valid_fee(o.commission, o.order.market, o.order.market_owner, o.order.market_owner,
                                     o.order.seller, o.expires) for o in self.vendor_leases)
                or any(not valid_cargo(o.cargo) or o.cargo.resource is not None or o.cargo.seller in (None, o.cargo.buyer)
                       or o.cargo.warehouse is not None or o.expires < AGREEMENT_TURNS or not valid_price(o.price, 1)
                       for o in self.food_agreements)):
            raise ValueError('Invalid city market agreements or warehouse stock')
