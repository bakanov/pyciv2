"""Clear cargo at city markets and apply resource leases and fresh food."""

from collections import Counter
from dataclasses import dataclass, replace
from itertools import chain
from random import Random

from .cities import VILLAGE_POPULATION_LIMIT, City, CitizenMood
from .city_economy import CityFood, city_food, city_production
from .city_growth import can_grow
from .corruption import corruption_levels
from .game_state import GameState
from . import harbor_commissions
from .harbor_policy import policy_for, project_value
from .harbor_routes import HarborRoutes
from .harbor_vendor import VendorBid as VendorBid, sell_to_vendor, vendor_bids
from .harbor_trade_state import (
    ASK_FEE, Cargo, FoodAgreement, FoodOrder, HarborTrade, MarketAccount, MarketDesignation, Point,
    ResourceLease, TraderWallet, VendorLease, WarehouseLot,
)
from .hydrology import Hydrology
from .player_economy import loan_payment_due, player_commerce
from .production_cost import city_building_cost, city_unit_cost
from .production_eligibility import can_build, can_train
from .rules import ResourceKind
from .trade_calculator import (
    AGREEMENT_TURNS, REGULAR_IMPORT_PREMIUM, TRADE_HARBOR_IMPORT_PREMIUM, CargoPrice, Freight, SellingCosts,
    automatic_commission, market_handling, quote_cargo, resource_benchmark,
)
from .trade_network import TradeNetwork
from .unit_rules import UnitDomain

LEASE_TURNS = AGREEMENT_TURNS


def enable_harbor_trade(game: GameState) -> None:
    from .trade_infrastructure import install_trade_infrastructure

    install_trade_infrastructure(game)
    if game.harbor_trade is not None:
        return
    seats = [p.civilization for p in game.players if p.included and not p.defeated and not p.barbarian]
    charter_count = max(1, len(seats) // 8)
    Random(game.seed ^ 0x484152424F52).shuffle(seats)
    if game.human_player in seats:
        seats.remove(game.human_player)
        seats.insert(0, game.human_player)
    game.harbor_trade = HarborTrade(frozenset(seats[:charter_count]))


@dataclass(frozen=True)
class Deposit:
    owner: int
    resource: int
    point: Point
    component: int


@dataclass(frozen=True)
class Shipment:
    cargo: Cargo
    price: CargoPrice
    freight: Freight
    quoted_turn: int

    def rank(self) -> tuple[int, int, int]:
        return self.price.buyer_cost, self.freight.weight, self.cargo.market


def point(city: City) -> Point:
    return city.x, city.y


class HarborMarket:
    def __init__(self, game: GameState, *, during_round: bool = False) -> None:
        assert game.harbor_trade is not None
        self.game = game
        self.book = game.harbor_trade
        self.during_round = during_round
        self.routes = HarborRoutes(game)
        self.cities = self.routes.cities
        self.market_buildings = {city.id: city for city in self.routes.markets}
        self.hydro = Hydrology.from_world(game.world) if self.market_buildings else None
        self.corruption = corruption_levels(game) if self.market_buildings else {}
        self.city_lists = {owner: [city for city in self.cities.values() if city.owner == owner]
                           for owner in sorted({city.owner for city in self.cities.values()})}
        self.ports = {owner: [city for city in cities if self.routes.ports.get(point(city)) == owner]
                      for owner, cities in self.city_lists.items()}
        self.market_slots = {city.id: (city.owner, tile.continent) for city in self.market_buildings.values()
                             if city.owner in self.book.merchants and (tile := game.world.tile_at(*point(city))) is not None}
        selected = {key: site.city for key, site in self.book.designations.items()
                    if self.market_slots.get(site.city) == key}
        # AI operators pick one candidate on each landmass. Their choice is
        # committed when they or a visitor first use the exchange.
        for city in sorted(self.market_buildings.values(), key=lambda c: (
                not self.routes.open_port(c), self.corruption.get(c.id, 0), -c.size, c.id)):
            slot = self.market_slots.get(city.id)
            if slot is not None and not game.is_human_controlled(game.players[city.owner]):
                previous = self.designated_market(city.id)
                if previous is None or not previous.locked:
                    selected.setdefault(slot, city.id)
        self.markets = {city_id: self.market_buildings[city_id] for city_id in selected.values()}
        self._networks: dict[int, TradeNetwork] = {}
        self._rations: dict[int, CityFood] = {}
        self._deposits: dict[int, dict[int, list[Deposit]]] = {}
        self._stock: dict[tuple[int, int, int], int] = {}
        self._reserved: set[Point] = set()
        self._restoring_leases = False
        self._supply_version: tuple[int, ...] | None = None
        self._income: dict[int, int] = {}
        self._claimed = {city.id: city.owner for city in game.cities}
        self._colonies = game.scenario.colony_owners(game.world) if self.market_buildings else {}
        rules = game.scenario.rules
        self.benchmarks: dict[int, int] = {}
        cheapest: dict[int, int] = {}
        for required, shields in chain(
            ((unit.required_resources, unit.shield_cost) for unit in rules.units),
            (((b.required_resource1, b.required_resource2), 10 * b.cost) for b in rules.buildings),
        ):
            for resource in required:
                if 0 <= resource < len(rules.resources):
                    cheapest[resource] = min(shields, cheapest.get(resource, shields))
        self.strategic = frozenset(cheapest)
        for index, kind in enumerate(rules.resources):
            if index in cheapest or kind.kind in (ResourceKind.STRATEGIC, ResourceKind.LUXURY):
                reference = 40 if kind.kind == ResourceKind.LUXURY else 20 if kind.kind == ResourceKind.STRATEGIC else 0
                self.benchmarks[index] = resource_benchmark(reference, cheapest.get(index, 0))

    def designated_market(self, city_id: int) -> MarketDesignation | None:
        slot = self.market_slots.get(city_id)
        choice = self.book.designations.get(slot) if slot is not None else None
        former = self.cities.get(choice.city) if choice is not None else None
        tile = self.game.world.tile_at(*point(former)) if former is not None else None
        return choice if former is not None and tile is not None and (former.owner, tile.continent) == slot else None

    def designate(self, owner: int, city_id: int) -> None:
        slot = self.market_slots.get(city_id)
        if slot is None or slot[0] != owner:
            raise ValueError('Choose a Marketplace in one of your merchant cities.')
        current = self.designated_market(city_id)
        if current is not None and current.city == city_id:
            return
        if current is not None and current.locked:
            raise ValueError(f'Trade has already started at {self.cities[current.city].name}.')
        for candidate in tuple(self.markets):
            if self.market_slots[candidate] == slot:
                self.markets.pop(candidate)
        self.book.designations[slot] = MarketDesignation(city_id)
        self.markets[city_id] = self.market_buildings[city_id]

    def begin_trading(self, city_id: int) -> None:
        if city_id not in self.markets:
            raise ValueError('This city is not a designated trade market.')
        current = self.designated_market(city_id)
        if current is not None and current.city != city_id:
            raise ValueError('This market designation changed.')
        if current is None or not current.locked:
            self.book.designations[self.market_slots[city_id]] = MarketDesignation(city_id, locked=True)

    def market_reachable(self, owner: int, market: int) -> bool:
        city = self.markets.get(market)
        return (city is not None and self.routes.can_deal(owner, city.owner)
                and (owner == city.owner or any(self.routes.delivery(owner, point(home), point(city)) is not None
                                               for home in self.city_lists.get(owner, ()))))

    def deposit(self, owner: int, market: int, gold: int) -> None:
        if owner not in self.book.merchants or not self.market_reachable(owner, market):
            raise ValueError('A treasury deposit requires a merchant charter and a reachable designated market.')
        player = self.game.players[owner]
        if type(gold) is not int or not 1 <= gold <= player.gold:
            raise ValueError('Deposit a positive whole amount within your national treasury balance.')
        self.begin_trading(market)
        player.gold -= gold
        wallet = self.book.wallets.setdefault((owner, market), TraderWallet())
        wallet.treasury_gold += gold
        self.invalidate_finance()
        self.book.record(self.game.turn, {owner},
                         f'Deposited {gold} treasury gold at {self.markets[market].name}.')

    def restore_designations(self) -> None:
        """Adopt a previously active venue on each landmass when opening an old save."""
        book = self.book
        ongoing = Counter(lease.cargo.market for lease in book.leases)
        ongoing.update(lease.order.market for lease in book.vendor_leases)
        ongoing.update(order.cargo.market for order in book.orders)
        ongoing.update(row.market for row in book.listings)
        ongoing.update(row.cargo.market for row in book.food_agreements)
        ongoing.update(lot.cargo.destination for lot in book.warehouse)
        ongoing.update(loan.market for loan in self.game.diplomacy.loans if loan.market is not None)
        funded: Counter[int] = Counter()
        for (_, site), wallet in book.wallets.items():
            funded[site] += wallet.balance
        activity = {site: account.shipments + account.hosting_fees for (site, owner), account in book.accounts.items()
                    if self.market_slots.get(site, (-1, -1))[0] == owner}
        ranked = sorted(self.market_slots, key=lambda site: (
            -ongoing[site], -activity.get(site, 0), -funded[site], site))
        for site in ranked:
            if ongoing[site] or funded[site] or activity.get(site, 0):
                book.designations.setdefault(self.market_slots[site], MarketDesignation(site, locked=True))

    def network(self, owner: int) -> TradeNetwork:
        if owner not in self._networks:
            self._networks[owner] = TradeNetwork(self.game, owner=owner, trade_with=owner)
        return self._networks[owner]

    def known(self, owner: int, resource: int) -> bool:
        prerequisite = self.game.scenario.rules.resources[resource].prerequisite
        return prerequisite < 0 or prerequisite in self.game.players[owner].known_technologies

    def income(self, owner: int) -> int:
        if owner not in self._income:
            self._income[owner] = player_commerce(
                self.game, self.game.players[owner], hydro=self.hydro,
            ).net_gold - loan_payment_due(self.game, owner)
        return self._income[owner]

    def invalidate_finance(self) -> None:
        self._income.clear()

    def commission(self, operator: int, party: int | None) -> int:
        if operator == party or operator not in self.book.merchants:
            return 0
        return automatic_commission(self.game.players[operator].gold, len(self.city_lists.get(operator, ())),
                                    self.income(operator))

    def venue_capacity(self, venue: City) -> int:
        # A chartered regional exchange dedicates additional staff to foreign trade.
        return venue.size + (4 if venue.owner in self.book.merchants else 0)

    def selling_costs(self, venue: City, seller: int, inbound: Freight, *, listing: bool = True) -> SellingCosts:
        if seller == venue.owner and seller in self.book.merchants:
            return SellingCosts()
        return SellingCosts(inbound.gold, market_handling(venue.size), round(100 * self.corruption.get(venue.id, 0)),
                            ASK_FEE if listing and seller != venue.owner else 0, self.commission(venue.owner, seller))

    def cash(self, owner: int) -> int:
        player = self.game.players[owner]
        if self.game.is_human_controlled(player):
            return max(0, player.gold)
        due = loan_payment_due(self.game, owner)
        # Keep the installment intact even under a very aggressive policy.
        reserve = 10 + 2 * len(self.city_lists.get(owner, ())) + 4 * max(0, -self.income(owner)) + due
        return max(0, player.gold - due - (reserve * policy_for(self.game, owner).reserve + 99) // 100)

    def food(self, city: City) -> CityFood:
        if city.id not in self._rations:
            self._rations[city.id] = city_food(self.game, city, self.hydro)
        return self._rations[city.id]

    def food_wanted(self, city: City) -> tuple[int, int, int]:
        food = self.food(city)
        traded = self.book.food_delta(city.id, city.owner, self.game.turn) if self.during_round else 0
        # Delivery and supply obligations are local to the same harvest.
        pending_in = sum(o.cargo.quantity for o in self.book.orders if o.cargo.destination == city.id
                         and o.cargo.buyer == city.owner)
        pending_out = sum(o.cargo.quantity for o in self.book.orders if o.cargo.source_city == city.id
                          and o.cargo.seller == city.owner)
        pending_in += sum(o.quantity for o in self.book.listings if o.side == 'bid' and o.resource is None
                          and (o.city, o.owner) == (city.id, city.owner))
        traded += pending_in - pending_out
        balance = food.surplus + city.food_stored + traded
        target = food.food_box if can_grow(self.game, city, self.hydro) else 0
        limit = 6 if city.owner in self.book.merchants else 4
        return (max(0, min(limit, target - balance)) if traded >= 0 else 0), balance, target

    def exportable_food(self, city: City) -> int:
        if city.is_village and city.owner not in self.book.merchants:
            return 0
        traded = self.book.food_delta(city.id, city.owner, self.game.turn) if self.during_round else 0
        if (traded > 0 or any(o.cargo.destination == city.id and o.cargo.buyer == city.owner
                             for o in self.book.orders)):
            return 0
        outgoing = sum(o.cargo.quantity for o in self.book.orders if o.cargo.source_city == city.id
                       and o.cargo.seller == city.owner)
        outgoing += sum(o.quantity for o in self.book.listings if o.side == 'ask' and o.resource is None
                        and (o.city, o.owner) == (city.id, city.owner))
        reserve = 0 if city.is_village and city.size >= VILLAGE_POPULATION_LIMIT else 1
        return max(0, self.food(city).surplus + traded - outgoing - reserve)

    def storable_food(self, city: City) -> int:
        if city.is_village and city.owner not in self.book.merchants:
            return 0
        held = sum(r.quantity for r in self.book.listings if r.side == 'ask' and r.resource is None
                   and (r.owner, r.city) == (city.owner, city.id))
        return max(0, city.food_stored + min(0, self.food(city).surplus) - held)

    def _deposit_stock(self, owner: int) -> dict[int, list[Deposit]]:
        if owner in self._deposits:
            return self._deposits[owner]
        inventory: dict[int, list[Deposit]] = {}
        networks = self.network(owner).segments.get(owner, {})
        components = {segment.network_id: segment for segment in networks.values()}
        for segment in components.values():
            if not any(resource in self.benchmarks for resource in segment.resource_counts):
                continue
            for site in segment.tiles:
                holder = self._claimed.get(self.game.ownership.get(site, -1), self._colonies.get(site))
                if holder != owner:
                    continue
                tile = self.game.world.tile_at(*site)
                if tile is None or tile.resource not in self.benchmarks or not self.known(owner, tile.resource):
                    continue
                deposit = Deposit(owner, tile.resource, site, segment.network_id)
                inventory.setdefault(tile.resource, []).append(deposit)
                key = owner, tile.resource, segment.network_id
                self._stock[key] = self._stock.get(key, 0) + 1
        for lots in inventory.values():
            lots.sort(key=lambda deposit: deposit.point)
        self._deposits[owner] = inventory
        return inventory

    def _remaining(self, deposit: Deposit) -> int:
        if deposit.point in self._reserved:
            return 0
        physical = self._stock[deposit.owner, deposit.resource, deposit.component]
        if self._restoring_leases:
            return physical
        for row in self.book.listings:
            if row.side == 'ask' and row.owner == deposit.owner and row.resource == deposit.resource:
                if row.origin == deposit.point:
                    return 0
                segment = self.network(deposit.owner).segments[deposit.owner].get(row.city)
                if segment is not None and segment.network_id == deposit.component:
                    physical -= 1
        return physical

    def surplus_resources(self, owner: int) -> set[int]:
        self._ensure_stock()
        return {resource for resource, lots in self._deposit_stock(owner).items()
                if any(self._remaining(lot) > 1 for lot in lots)}

    def _deposit(self, cargo: Cargo) -> Deposit | None:
        if cargo.seller is None or cargo.resource is None:
            return None
        return next((d for d in self._deposit_stock(cargo.seller).get(cargo.resource, ())
                     if d.point == cargo.origin and self._remaining(d) > 1), None)

    def seller_reservation(self, deposit: Deposit) -> int:
        benchmark = self.benchmarks[deposit.resource]
        return (benchmark * (65 - 5 * min(4, self._remaining(deposit) - 2)) + 99) // 100

    def legs(self, cargo: Cargo, *, introduced: bool = False, wholesale: bool = False,
             existing: bool = False) -> tuple[Freight, Freight, Freight] | None:
        buyer, seller = cargo.buyer, cargo.seller
        venues = self.market_buildings if existing or self._restoring_leases else self.markets
        market, destination = venues.get(cargo.market), self.cities.get(cargo.destination)
        if market is None or destination is None or market.owner != cargo.market_owner or destination.owner != buyer:
            return None
        routes = self.routes
        if not routes.can_deal(buyer, market.owner):
            return None
        if seller is not None:
            if (not routes.can_deal(seller, market.owner) or routes.restricted(buyer, seller)
                    or (not cargo.brokered and not (introduced or cargo.introduced) and not routes.can_deal(buyer, seller))):
                return None
        if cargo.brokered and (market.owner not in self.book.merchants or market.owner in (buyer, seller)):
            return None
        if cargo.warehouse is not None:
            lot = next((lot for lot in self.book.warehouse if lot.id == cargo.warehouse), None)
            if (lot is None or lot.cargo.destination != market.id or lot.cargo.buyer != market.owner
                    or seller != market.owner or seller not in self.book.merchants or cargo.origin != point(market)
                    or cargo.resource != lot.resource or cargo.quantity != lot.cargo.quantity
                    or lot.cargo.seller is None or routes.restricted(buyer, lot.cargo.seller)):
                return None
        if cargo.resource is None:
            if not wholesale and routes.ports.get(point(destination)) != buyer:
                return None
            if seller is not None and cargo.warehouse is None:
                source = self.cities.get(cargo.source_city if cargo.source_city is not None else -1)
                if (source is None or source.owner != seller or source.id == destination.id
                        or point(source) != cargo.origin):
                    return None
                if point(source) not in routes.ports and self.book.merchants.isdisjoint((buyer, seller, market.owner)):
                    return None
                if buyer == seller and buyer not in self.book.merchants:
                    return None
        if seller is None:
            entry = self.cities.get(cargo.entry_port if cargo.entry_port is not None else -1)
            if (entry is None or entry.owner != buyer or point(entry) != cargo.origin or not routes.open_port(entry)
                    or (cargo.resource is None and (entry.id != destination.id or entry.id != market.id))):
                return None
        outward = routes.delivery(buyer, point(market), point(destination))
        if outward is None:
            return None
        border = (routes.delivery(buyer, point(market), point(destination), to_border=True)
                  if buyer != market.owner and not wholesale else outward)
        if border is None:
            return None
        carrier = market.owner if cargo.brokered else buyer if seller is None else seller
        inward = routes.delivery(carrier, cargo.origin, point(market))
        return (inward, outward, border) if inward is not None else None

    def _freight(self, cargo: Cargo, *, introduced: bool = False, existing: bool = False) -> Freight | None:
        legs = self.legs(cargo, introduced=introduced, existing=existing)
        return None if legs is None else legs[0] + legs[1]

    def import_premium(self, cargo: Cargo) -> int:
        entry = self.cities.get(cargo.entry_port) if cargo.entry_port is not None else None
        if entry is not None and point(entry) in self.routes.trade_ports:
            return TRADE_HARBOR_IMPORT_PREMIUM
        return REGULAR_IMPORT_PREMIUM

    def evaluate(self, cargo: Cargo, value: int, cheapest_peer: int | None = None, *,
                 posted_price: int | None = None, wholesale: bool = False, local_peer: int | None = None) -> Shipment | None:
        legs = self.legs(cargo, introduced=posted_price is not None, wholesale=wholesale)
        if legs is None:
            return None
        inward, outward, billable = legs
        venue = self.markets[cargo.market]
        trader = cargo.seller
        floor: int | None
        quote: CargoPrice | None
        if cargo.warehouse is not None:
            lot = next(lot for lot in self.book.warehouse if lot.id == cargo.warehouse)
            if lot.sold_until is not None or lot.sell_by < self.game.turn:
                return None
            floor = lot.price.buyer_cost + 1
            benchmark = floor + max(0, (floor * (policy_for(self.game, cargo.market_owner).markup - 65)) // 300)
        elif cargo.resource is None:
            benchmark = cargo.quantity * 2
            floor = cargo.quantity if cargo.seller is not None else None
            if cargo.seller is not None:
                source = self.cities[cargo.source_city] if cargo.source_city is not None else None
                if source is None or (self.storable_food(source) if wholesale else self.exportable_food(source)) < cargo.quantity:
                    return None
        else:
            if cargo.resource not in self.benchmarks or not self.known(cargo.buyer, cargo.resource):
                return None
            benchmark = self.benchmarks[cargo.resource]
            floor = None
            if cargo.seller is not None:
                deposit = self._deposit(cargo)
                if deposit is None:
                    return None
                floor = self.seller_reservation(deposit)
            elif cargo.resource not in self.strategic:
                return None
        turns = 1 if cargo.resource is None else AGREEMENT_TURNS
        seller_cost = self.selling_costs(venue, trader, inward) if trader is not None else SellingCosts()
        if trader == cargo.buyer:
            # Domestic transfers require no actual payment for the goods.
            if cargo.buyer in self.book.merchants and cargo.buyer == venue.owner:
                quote = CargoPrice(0, value - (floor or 0), 0, 0, 0, 0, 0, 0, 0, 0)
            else:
                benchmark = benchmark if floor is None else floor
                loss = seller_cost.loss(benchmark)
                cost = seller_cost.freight + seller_cost.handling + loss + billable.gold
                quote = CargoPrice(cost, value - cost - (floor or 0), 0, 0, 0, 0, billable.gold,
                                   seller_cost.handling, loss, 0, seller_freight=seller_cost.freight)
        else:
            quote = quote_cargo(benchmark, value, seller_cost,
                                0 if cargo.buyer == venue.owner and cargo.buyer in self.book.merchants else billable.gold,
                                self.commission(venue.owner, cargo.buyer), seller_floor=floor, cheapest_peer=cheapest_peer,
                                markup=policy_for(self.game, venue.owner).markup if cargo.brokered else None,
                                ask=posted_price, turns=turns, import_premium=self.import_premium(cargo),
                                local_peer=local_peer)
        return Shipment(cargo, quote, inward + outward, self.game.turn) if quote is not None else None

    def _reserve_export(self, deposit: Deposit) -> None:
        resource = deposit.resource
        self._reserved.add(deposit.point)
        self._stock[deposit.owner, deposit.resource, deposit.component] -= 1
        seller_regions = self.network(deposit.owner).segments[deposit.owner]
        for site, segment in seller_regions.items():
            if segment.network_id == deposit.component:
                delta = self.book.stock.setdefault((site, deposit.owner), {})
                delta[resource] = delta.get(resource, 0) - 1

    def _apply_stock(self, cargo: Cargo, deposit: Deposit | None) -> None:
        resource = cargo.resource
        assert resource is not None
        if deposit is not None:
            self._reserve_export(deposit)
        # The buyer can supply another factory only over its own road and harbor routes.
        root = point(self.cities[cargo.destination])
        for city in self.city_lists[cargo.buyer]:
            if self.routes.delivery(cargo.buyer, root, point(city), domestic=True) is not None:
                delta = self.book.stock.setdefault((city.id, city.owner), {})
                delta[resource] = delta.get(resource, 0) + 1

    def _version(self) -> tuple[int, ...]:
        return (id(self.book.leases), len(self.book.leases), id(self.book.vendor_leases),
                len(self.book.vendor_leases), len(self.book.warehouse), self.game.turn)

    def _ensure_stock(self) -> None:
        if self._supply_version != self._version():
            self.refresh_leases()

    def refresh_leases(self) -> None:
        self._restoring_leases = True
        self.book.stock.clear()
        self._deposits.clear()
        self._stock.clear()
        self._reserved.clear()
        active = []
        vendor_active = []
        for contract in self.book.vendor_leases:
            order = contract.order
            if order.resource is None or contract.expires <= self.game.turn:
                harbor_commissions.release(self.game, contract.commission)
                continue
            if contract.commission is not None:
                from .harbor_vendor import vendor_route
                if vendor_route(self, order, existing=True) is None:
                    harbor_commissions.release(self.game, contract.commission)
                    contract = replace(contract, commission=None)
            # The merchants prepaid for this specific source. Closing its road
            # or market cannot release it for another paid lease before expiry.
            vendor_active.append(contract)
            deposit = next((d for d in self._deposit_stock(order.seller).get(order.resource, ())
                            if d.point == order.origin), None)
            if deposit is not None:
                if self._remaining(deposit) > 1:
                    self._reserve_export(deposit)
                else:
                    self._reserved.add(deposit.point)
        self.book.vendor_leases = vendor_active
        warehouses = []
        for lot in self.book.warehouse:
            c = lot.cargo
            home = self.market_buildings.get(c.destination)
            if (home is None or home.owner != c.buyer or c.buyer not in self.book.merchants
                    or (lot.sell_by < self.game.turn if lot.sold_until is None else lot.sold_until <= self.game.turn)
                    or self.legs(c, wholesale=True) is None):
                self._close_warehouse_lot(lot)
                continue
            if c.resource is not None:
                deposit = self._deposit(c)
                if deposit is None:
                    self._close_warehouse_lot(lot)
                    continue
                self._reserve_export(deposit)
            warehouses.append(lot)
        self.book.warehouse = warehouses
        for lease in self.book.leases:
            cargo = lease.cargo
            if (lease.expires <= self.game.turn or cargo.resource is None or cargo.resource not in self.benchmarks
                    or self._freight(cargo, introduced=any(contract.cargo == cargo for contract in self.book.hosting_contracts)) is None or not self.known(cargo.buyer, cargo.resource)):
                harbor_commissions.release(self.game, lease.commission)
                self._end_lease(lease, 'expired' if lease.expires <= self.game.turn else 'lost its market or route')
                continue
            deposit = self._deposit(cargo) if cargo.warehouse is None else None
            if cargo.seller is not None and cargo.warehouse is None and deposit is None:
                harbor_commissions.release(self.game, lease.commission)
                self._end_lease(lease, 'lost its surplus deposit')
                continue
            self._apply_stock(cargo, deposit)
            active.append(lease)
        self.book.leases = active
        live_stock = {lease.cargo.warehouse for lease in active}
        broken = [lot for lot in warehouses if lot.sold_until is not None and lot.id not in live_stock]
        if broken:
            for lot in broken:
                self._close_warehouse_lot(lot)
                self.book.warehouse.remove(lot)
            self.refresh_leases()
            return
        self._restoring_leases = False
        self._supply_version = self._version()

    def _close_warehouse_lot(self, lot: WarehouseLot) -> None:
        if lot.resource is None:
            return
        fee = lot.commission if lot.sold_until is not None else harbor_commissions.schedule(
            lot.cargo, lot.price, self.game.turn)
        harbor_commissions.release(self.game, fee)

    def _end_lease(self, lease: ResourceLease, reason: str) -> None:
        cargo = lease.cargo
        parties = {cargo.market_owner, cargo.buyer}
        if cargo.seller is not None:
            parties.add(cargo.seller)
        if cargo.resource is not None and 0 <= cargo.resource < len(self.game.scenario.rules.resources):
            good = self.game.scenario.rules.resources[cargo.resource].name
            city = self.cities.get(cargo.destination)
            where = f' for {city.name}' if city else ''
            self.book.record(self.game.turn, parties, f'{good} lease{where} {reason}.')

    def vendor_bids(self, seller: int, *, venue: int | None = None) -> list[VendorBid]:
        self._ensure_stock()
        return vendor_bids(self, seller, venue)

    def sell_to_vendor(self, bid: VendorBid) -> None:
        # External callers can retain an earlier desk across a capture or sale.
        # Rebuild its physical supply and validate the price before filling it.
        desk = self if self.during_round else HarborMarket(self.game)
        if desk is not self:
            desk.refresh_leases()
        sell_to_vendor(desk, bid)
        desk._supply_version = desk._version()
        if desk is not self:
            self.refresh_leases()

    def resource_wanted(self, city: City, *, manual: bool = False) -> dict[int, int]:
        rules = self.game.scenario.rules
        player = self.game.players[city.owner]
        available = self.network(city.owner).resources_available(city)
        values: dict[int, int] = {}
        if manual:
            return {resource: 3 * price for resource, price in self.benchmarks.items()
                    if not available.get(resource) and self.known(city.owner, resource)}

        # Price only an unlock the city could actually use. The full production
        # rules still apply when testing hypothetical access to one more good.
        industry = policy_for(self.game, city.owner).industry
        network = self.network(city.owner)
        town_is_free = (city.producing_unit is None and city.producing_building is None)
        queued_left = city_production(self.game, city, self.corruption.get(city.id, 0), self.hydro)
        rate = queued_left.useful
        wait = 0 if town_is_free else min(LEASE_TURNS, queued_left.turns or LEASE_TURNS)
        known_missing = frozenset(r for r in self.benchmarks if not available.get(r) and self.known(city.owner, r))

        def willingness(required: tuple[int, ...], shields: int, queued: bool, index: int, unit: bool) -> None:
            missing = {r for r in required if r >= 0 and not available.get(r)}
            if len(missing) != 1 or not missing.issubset(known_missing):
                return
            resource = next(iter(missing))
            stored = city.shields_stored if queued else 0
            remaining = max(0, shields - stored)
            if rate <= 0 and remaining > 0:
                return
            turns = (remaining + max(1, rate) - 1) // max(1, rate) + (0 if queued else wait)
            if turns > LEASE_TURNS:
                return
            extra = frozenset(missing)
            if unit and not can_train(self.game, city, index, network=network, extra_resources=extra):
                return
            if not unit and not can_build(self.game, city, index, network=network,
                                          hydro=self.hydro, extra_resources=extra):
                return
            # A stalled queue has immediate value. Potential future projects
            # pay a discount for waiting and for other production priorities.
            base = self.benchmarks[resource]
            value = project_value(base, shields, rate, wait, stored, queued, industry)
            values[resource] = max(values.get(resource, 0), value)

        for index, unit in enumerate(rules.units):
            if (unit.required_resources and city.owner in unit.available_to and unit.population_cost < city.size
                    and not unit.unproducible and (unit.prerequisite < 0 or unit.prerequisite in player.known_technologies)):
                willingness(unit.required_resources, city_unit_cost(self.game, city, unit),
                            index == city.producing_unit, index, True)
        for index, building in enumerate(rules.buildings):
            required = (building.required_resource1, building.required_resource2)
            if (max(required) >= 0 and building.population_cost < city.size
                    and (building.required_advance < 0 or building.required_advance in player.known_technologies)
                    and building.rendered_obsolete_by not in player.known_technologies):
                willingness(required, city_building_cost(self.game, city, building),
                            index == city.producing_building, index, False)
        if city.id in self.markets or point(city) in self.routes.ports:
            from .worker_rules import is_worker_prototype, order_key
            railroad = next((job for job in rules.worker_jobs if order_key(job) == 'BuildRailroad'), None)
            has_worker = any(unit.owner == city.owner and (unit.x, unit.y) == point(city)
                             and is_worker_prototype(rules.units[unit.prototype]) for unit in self.game.units)
            if has_worker and railroad is not None and railroad.prerequisite in player.known_technologies:
                missing = {resource for resource in railroad.required_resources if resource >= 0 and not available.get(resource)}
                if len(missing) == 1 and missing.issubset(known_missing):
                    resource = next(iter(missing))
                    base = self.benchmarks[resource]
                    values[resource] = max(values.get(resource, 0), base + (base * industry + 50) // 100)
        unhappy = sum(resident.mood == CitizenMood.UNHAPPY for resident in city.residents)
        if unhappy or city.disorder:
            for resource in known_missing:
                if rules.resources[resource].kind == ResourceKind.LUXURY:
                    value = self.benchmarks[resource] + 8 * min(4, unhappy) + 18 * city.disorder
                    values[resource] = max(values.get(resource, 0), value * industry // 100)
        return values

    def _peer_quotes(self, city: City, resource: int | None, quantity: int, value: int, *,
                     sponsor: int | None, sell: bool, broker: bool, venue: int | None = None) -> list[Shipment]:
        offers = []
        buyer = city.owner
        venues = self.markets.values() if venue is None else [self.markets[venue]] if venue in self.markets else []
        for market in venues:
            if ((broker and market.owner != sponsor) or not self.routes.can_deal(buyer, market.owner)
                    or self.routes.delivery(buyer, point(market), point(city)) is None):
                continue
            for seller, cities in self.city_lists.items():
                if (self.routes.restricted(buyer, seller) or not self.routes.can_deal(seller, market.owner)
                        or (sell and seller != sponsor)
                        or (sponsor != seller and self.game.is_human_controlled(self.game.players[seller]))):
                    continue
                if seller == buyer and (resource is not None or sell or broker):
                    continue
                can_broker = (market.owner in self.book.merchants and market.owner not in (buyer, seller)
                              and (sponsor == market.owner or not self.game.is_human_controlled(
                                  self.game.players[market.owner])))
                roles = (True, False) if can_broker else (False,)
                for resale in roles:
                    if broker and not resale:
                        continue
                    origins: list[tuple[Point, int | None]]
                    if resource is None:
                        origins = [(point(farm), farm.id) for farm in cities
                                   if farm.id != city.id and self.exportable_food(farm) >= quantity]
                    else:
                        origins = [(deposit.point, None)
                                   for deposit in self._deposit_stock(seller).get(resource, ())
                                   if self._remaining(deposit) > 1]
                    for origin, source in origins:
                        cargo = Cargo(buyer, city.id, market.id, market.owner, seller, origin, source,
                                      resource, quantity, brokered=resale)
                        shipment = self.evaluate(cargo, value)
                        if shipment is not None:
                            offers.append(shipment)
        return offers

    def options(self, city: City, resource: int | None, value: int, quantity: int = 1, *,
                sponsor: int | None = None, sell: bool = False, broker: bool = False,
                manual: bool = False, venue: int | None = None, include_unfunded: bool = False) -> list[Shipment]:
        self._ensure_stock()
        buyer = city.owner
        # A player may choose an expensive shipment for their own city. Foreign
        # counterparties and all automated choices still require positive value.
        discretionary = manual and sponsor == buyer and self.game.is_human_controlled(self.game.players[buyer])
        if resource is None and self.routes.ports.get(point(city)) != buyer:
            return []
        # A vendor compares against all deliverable peer offers. The price of
        # the same cargo stays unchanged when the player filters the venue list.
        comparison_needed = not (sell or broker) and bool(self.ports.get(buyer))
        peer = self._peer_quotes(city, resource, quantity, value, sponsor=sponsor, sell=sell, broker=broker,
                                 venue=None if comparison_needed else venue)
        affordable = [q for q in peer if (venue is None or q.cargo.market == venue)
                      and (include_unfunded or self.funded(q)) and (discretionary or q.price.buyer_gain > 0)]
        if sell or broker:
            return affordable
        peer_prices: dict[int, int] = {}
        if comparison_needed:
            for q in peer:
                if q.cargo.seller != buyer:
                    cost = q.price.buyer_cost
                    peer_prices[q.cargo.market] = min(peer_prices.get(q.cargo.market, cost), cost)
        for warehouse in self.book.warehouse:
            c = warehouse.cargo
            home = self.markets.get(c.destination)
            if (home is None or home.owner == buyer or (not comparison_needed and venue is not None and home.id != venue)
                    or (resource, quantity) != (c.resource, c.quantity) or warehouse.sold_until is not None):
                continue
            retail = Cargo(buyer, city.id, home.id, home.owner, home.owner, point(home), None,
                           resource, quantity, introduced=True, warehouse=warehouse.id)
            stored = self.evaluate(retail, value)
            if stored is None:
                continue
            cost = stored.price.buyer_cost
            if comparison_needed:
                peer_prices[home.id] = min(peer_prices.get(home.id, cost), cost)
            if ((venue is None or home.id == venue) and (include_unfunded or self.funded(stored))
                    and (discretionary or stored.price.buyer_gain > 0)):
                affordable.append(stored)
        reference = min(peer_prices.values(), default=None)
        venues = self.markets.values() if venue is None else [self.markets[venue]] if venue in self.markets else []
        for market in venues:
            local = peer_prices.get(market.id) if resource is not None else None
            for port in self.ports[buyer]:
                if not self.routes.open_port(port):
                    continue
                cargo = Cargo(buyer, city.id, market.id, market.owner, None, point(port), None, resource, quantity, port.id)
                shipment = self.evaluate(cargo, value, reference, local_peer=local)
                if shipment and (include_unfunded or self.funded(shipment)) and (discretionary or shipment.price.buyer_gain > 0):
                    affordable.append(shipment)
        return affordable

    def advance_agreements(self) -> None:
        def credit[T: (ResourceLease, VendorLease, WarehouseLot)](record: T) -> T:
            earned = harbor_commissions.accrue(self.game, record.commission)
            return record if earned == record.commission else replace(record, commission=earned)

        self.book.leases[:] = [credit(record) for record in self.book.leases]
        self.book.vendor_leases[:] = [credit(vendor) for vendor in self.book.vendor_leases]
        self.book.warehouse[:] = [credit(lot) for lot in self.book.warehouse]
        for agreement in list(self.book.food_agreements):
            cargo = agreement.cargo
            freight = self._freight(cargo, existing=True)
            if agreement.expires <= self.game.turn or freight is None:
                self.book.food_agreements.remove(agreement)
                continue
            source = self.cities.get(cargo.source_city if cargo.source_city is not None else -1)
            destination = self.cities[cargo.destination]
            q = Shipment(cargo, agreement.price, freight, self.game.turn)
            if (source is not None and self.exportable_food(source) >= cargo.quantity
                    and self.food_wanted(destination)[0] >= cargo.quantity and self.funded(q)):
                self.settle(q, existing_food=True)

    def food_options(self, city: City, *, sponsor: int | None = None,
                     sell: bool = False, broker: bool = False, manual: bool = False,
                     venue: int | None = None, include_unfunded: bool = False) -> list[Shipment]:
        wanted, balance, target = self.food_wanted(city)
        quotes = []
        for quantity in range(1, wanted + 1):
            value = (6 if city.owner in self.book.merchants and city.id in self.markets else 4) * quantity
            if self.game.is_human_controlled(self.game.players[city.owner]):
                value += 4 * min(quantity, max(0, -balance)) + 3 * int(target > 0 and balance + quantity >= target)
            else:
                # Value a delivery by the harvests saved and whether it keeps
                # a resident alive. A naturally full granary needs no purchase.
                surplus = self.food(city).surplus
                remaining = max(0, target - balance)
                if surplus > 0:
                    saved = ((remaining + surplus - 1) // surplus
                             - (max(0, remaining - quantity) + surplus - 1) // surplus)
                else:
                    saved = int(0 < remaining <= quantity)
                hub = city.owner in self.book.merchants and city.id in self.markets
                value = quantity * (2 + int(hub)) + (2 + 2 * int(hub)) * saved
                if balance < 0 <= balance + quantity:
                    value += 25
                if city.disorder and balance >= 0:
                    value //= 2
                value = (value * policy_for(self.game, city.owner).growth + 50) // 100
            quotes.extend(self.options(city, None, value, quantity, sponsor=sponsor, sell=sell, broker=broker, manual=manual,
                                       venue=venue, include_unfunded=include_unfunded))
        return quotes

    def funded(self, shipment: Shipment) -> bool:
        c, p = shipment.cargo, shipment.price
        return (self.book.available(c.buyer, c.market) >= p.buyer_cost
                and (not c.brokered or self.book.available(c.market_owner, c.market) >= p.seller_price))

    def schedule_food(self, quote: Shipment, sponsor: int) -> None:
        cargo = quote.cargo
        if (cargo.resource is not None or sponsor not in (cargo.buyer, cargo.seller, cargo.market_owner)
                or any(o.cargo == cargo for o in self.book.orders)):
            raise ValueError('That food delivery is unavailable or already scheduled.')
        fresh = HarborMarket(self.game)
        fresh._ensure_stock()
        fresh._verify_quote(quote)
        if not self.funded(quote):
            raise ValueError('Insufficient trading gold at this market for the food order.')
        fresh.begin_trading(cargo.market)
        self.book.orders.append(FoodOrder(cargo, sponsor, quote.price.buyer_cost,
                                          quote.price.seller_price if cargo.brokered else 0))

    def _verify_quote(self, quote: Shipment) -> None:
        c = quote.cargo
        if quote.quoted_turn != self.game.turn:
            raise ValueError('That quote has expired. Request a price for this turn.')
        if c.buyer not in self.city_lists or c.destination not in self.cities:
            raise ValueError('The destination is no longer available.')
        price = quote.price
        value = price.buyer_cost + price.buyer_gain + (c.quantity if c.seller == c.buyer else 0)
        if c.resource is None:
            wanted, _, _ = self.food_wanted(self.cities[c.destination])
            if wanted < c.quantity:
                raise ValueError('That food delivery is no longer needed or already scheduled.')
        elif self.network(c.buyer).resources_available(self.cities[c.destination]).get(c.resource):
            raise ValueError('That resource is already supplied.')
        # Use the same wholesale path and premium as the live exchange.
        sponsor = (c.seller if c.seller is not None and self.game.is_human_controlled(self.game.players[c.seller])
                   else c.market_owner if c.brokered else c.buyer)
        possible = self.options(self.cities[c.destination], c.resource, value, c.quantity, sponsor=sponsor,
                                manual=True, venue=c.market, include_unfunded=True)
        if quote not in possible:
            raise ValueError('The price, source, or route has changed.')

    def settle(self, shipment: Shipment, *, lease_starts_next_turn: bool = False, sign_food: bool = False,
               existing_food: bool = False) -> None:
        cargo, price = shipment.cargo, shipment.price
        buyer, seller, market = cargo.buyer, cargo.seller, cargo.market_owner
        if shipment.quoted_turn != self.game.turn:
            raise ValueError('That quote has expired.')
        if not self.during_round:
            # Price/stock checks must observe the live world even if a caller
            # cached a quote across map edits, war declarations, or another fill.
            fresh = HarborMarket(self.game)
            fresh._ensure_stock()
            fresh._verify_quote(shipment)
        self._ensure_stock()
        if cargo.resource is not None and self.network(buyer).resources_available(self.cities[cargo.destination]).get(cargo.resource):
            raise ValueError('That resource is already supplied.')
        if cargo.resource is None and self.food_wanted(self.cities[cargo.destination])[0] < cargo.quantity:
            raise ValueError('The destination can no longer receive that much food.')
        lot = next((lot for lot in self.book.warehouse if lot.id == cargo.warehouse), None)
        if cargo.warehouse is not None and (lot is None or lot.sold_until is not None or lot.sell_by < self.game.turn):
            raise ValueError('That warehouse lot is no longer available.')
        deposit = None if lot is not None else self._deposit(cargo)
        if cargo.resource is not None and seller is not None and deposit is None and lot is None:
            raise ValueError('That surplus deposit is no longer available.')
        if price.buyer_cost < 0 or not self.funded(shipment):
            raise ValueError('Insufficient trading gold at this market to cover the delivered or wholesale price.')
        if cargo.resource is None and seller is not None and lot is None and (cargo.source_city is None
                or self.exportable_food(self.cities[cargo.source_city]) < cargo.quantity):
            raise ValueError('The food supply changed.')
        self.pay_shipment(shipment, existing_food=existing_food)
        self.record_shipment(shipment)
        start = self.game.turn + int(lease_starts_next_turn)
        if cargo.resource is not None:
            self._apply_stock(cargo, deposit)
            end = start + AGREEMENT_TURNS
            fee = harbor_commissions.schedule(cargo, price, start)
            self.book.leases.append(ResourceLease(cargo, end, harbor_commissions.accrue(self.game, fee)))
            if lot is not None:
                self._activate_wholesale(lot, start, end)
            self._supply_version = self._version()
        else:
            key = cargo.destination, buyer
            self.book.food[key] = self.book.food.get(key, 0) + cargo.quantity
            if lot is not None:
                self.book.warehouse.remove(lot)
            elif seller is not None and cargo.source_city is not None:
                key = cargo.source_city, seller
                self.book.food[key] = self.book.food.get(key, 0) - cargo.quantity
            harbor_commissions.spot_commission(self.game, cargo, price)
            if (sign_food and seller is not None and buyer != seller and lot is None
                    and not any(o.cargo == cargo for o in self.book.food_agreements)):
                renewal = replace(price, seller_gold=price.seller_gold + price.market_fee, market_fee=0)
                self.book.food_agreements.append(FoodAgreement(cargo, renewal, self.game.turn + AGREEMENT_TURNS))

    def pay_shipment(self, shipment: Shipment, *, existing_food: bool = False) -> None:
        c, p = shipment.cargo, shipment.price
        if not self.funded(shipment):
            raise ValueError('Insufficient trading gold at this market.')
        if existing_food:
            if not any(row.cargo == c and row.price == p and row.expires > self.game.turn
                       for row in self.book.food_agreements):
                raise ValueError('There is no active food agreement for this shipment.')
        else:
            self.begin_trading(c.market)
        # The broker buys at wholesale before reselling. No leg can use the
        # customer's future payment or another city's proceeds as funding.
        if c.brokered:
            self.book.pay(c.market_owner, c.market, p.seller_price)
        if p.buyer_cost:
            self.book.pay(c.buyer, c.market, p.buyer_cost, vendor=c.seller is None)
        if c.seller is not None and c.seller != c.buyer:
            self.book.sale(c.seller, c.market, p.seller_gold)
        if c.brokered:
            self.book.sale(c.market_owner, c.market, p.seller_price + p.broker_gold)
        if p.market_fee:
            self.book.service_fee(c.market_owner, c.market, p.market_fee)
            self.book.receipts[c.market_owner] = self.book.receipts.get(c.market_owner, 0) + p.market_fee

    def record_shipment(self, shipment: Shipment) -> None:
        cargo, price = shipment.cargo, shipment.price
        buyer, seller, market = cargo.buyer, cargo.seller, cargo.market_owner
        lot = next((lot for lot in self.book.warehouse if lot.id == cargo.warehouse), None)
        margin = price.broker_gold if lot is None else price.seller_gold - lot.price.buyer_cost
        account = self.book.accounts.setdefault((cargo.market, market), MarketAccount())
        account.shipments += 1
        account.delivered_gold += price.buyer_cost
        if buyer != market:
            account.foreign_buyers += 1
        account.foreign_fees += price.market_fee
        if cargo.brokered or cargo.warehouse is not None:
            account.resales += 1
            account.resale_margin += margin
            self.book.margins[market] = self.book.margins.get(market, 0) + margin
        if cargo.resource is None:
            account.food += cargo.quantity
        else:
            account.leases += 1
        host, destination = self.cities[cargo.market].name, self.cities[cargo.destination].name
        good = f'{cargo.quantity} food' if cargo.resource is None else self.game.scenario.rules.resources[cargo.resource].name
        parties = {buyer, market} if seller is None else {buyer, seller, market}
        self.book.record(self.game.turn, parties, f'{good} to {destination} via {host} · {price.buyer_cost} gold')

    def _activate_wholesale(self, lot: WarehouseLot, start: int, end: int) -> None:
        # A prepaid warehouse lot supplies a full term from activation.
        fee = harbor_commissions.schedule(lot.cargo, lot.price, start)
        self.book.warehouse[self.book.warehouse.index(lot)] = replace(
            lot, sold_until=end, commission=harbor_commissions.accrue(self.game, fee))

    def sell_for_ai(self, owner: int, *, grain_only: bool = False, resource_only: bool = False) -> None:
        # Keep a small working balance at a venue a city can actually reach.
        # Prefer selling spare grain. A deposit lease excludes competing buyers
        # for ten turns, so reserve the last extra copy for a funded peer first.
        if not self.markets:
            return
        profile = policy_for(self.game, owner)
        merchant = owner in self.book.merchants
        target = max(6, (32 if merchant else 23) * profile.reserve // 100)
        best: tuple[tuple[int, int, int], VendorBid] | None = None
        for venue in self.markets.values():
            if self.book.available(owner, venue.id) >= target:
                continue
            bids = self.vendor_bids(owner, venue=venue.id)
            for bid in bids:
                order = bid.order
                is_grain = order.resource is None
                if (grain_only and not is_grain) or (resource_only and is_grain):
                    continue
                if is_grain:
                    source = self.cities[order.source_city] if order.source_city is not None else None
                    if source is None or source.food_stored - order.quantity < max(2, self.food(source).food_box // 4):
                        continue
                    if self.food(source).surplus <= 0:
                        continue
                elif self.book.opened(owner, venue.id) and self.book.balance(owner, venue.id) > 0:
                    continue
                # Concentrate working capital where it buys meaningful lots.
                # An existing stake and a local port or market make that easier.
                local = int(venue.owner == owner)
                score = (min(target - self.book.available(owner, venue.id), bid.proceeds)
                         + 6 * local + 3 * int(is_grain) + 2 * int(self.book.balance(owner, venue.id) > 0))
                rank = score, -bid.freight.weight, -venue.id
                if best is None or rank > best[0]:
                    best = rank, bid
        if best is not None:
            self.sell_to_vendor(best[1])

    def buy_for_ai(self, owner: int) -> None:
        if not any(self.book.available(owner, venue) > 0 for venue in self.markets):
            return
        opportunities: list[tuple[Shipment, City, int | None, int]] = []
        for city in self.city_lists[owner]:
            for resource, value in self.resource_wanted(city).items():
                offers = self.options(city, resource, value)
                if offers:
                    opportunities.append((min(offers, key=Shipment.rank), city, resource, value))
            if point(city) in self.routes.ports:
                food = self.food_options(city)
                if food:
                    best = max(food, key=lambda offer: (offer.price.buyer_gain, -offer.price.buyer_cost))
                    opportunities.append((best, city, None, 0))

        def priority(item: tuple[Shipment, City, int | None, int]) -> tuple[float, int, int]:
            price = item[0].price
            # A mix of absolute benefit and rate of return gives a cheap
            # starvation rescue its turn ahead of a speculative lease.
            return price.buyer_gain / (4 + price.buyer_cost) ** 0.6, price.buyer_gain, -price.buyer_cost

        changed = False
        for quote, city, lot, value in sorted(opportunities, key=priority, reverse=True):
            if lot is not None and self.network(owner).resources_available(city).get(lot):
                continue
            if changed:
                offers = self.food_options(city) if lot is None else self.options(city, lot, value)
                if not offers:
                    continue
                quote = max(offers, key=lambda offer: (offer.price.buyer_gain, -offer.price.buyer_cost,
                                                        -offer.freight.weight, -offer.cargo.market))
            self.settle(quote)
            changed = True


def clear_harbor_markets(game: GameState, markets: HarborMarket | None = None) -> None:
    if game.harbor_trade is None:
        return
    if markets is None:
        markets = HarborMarket(game, during_round=True)
        markets.refresh_leases()
    else:
        # The governor can replace city records while keeping the route layout.
        markets.cities.update((city.id, city) for city in game.cities if city.id in markets.cities)
        markets.market_buildings = {site: markets.cities[site] for site in markets.market_buildings}
        markets.markets = {site: markets.cities[site] for site in markets.markets}
        markets.city_lists = {owner: [markets.cities[city.id] for city in towns]
                              for owner, towns in markets.city_lists.items()}
        markets.ports = {owner: [markets.cities[city.id] for city in towns]
                         for owner, towns in markets.ports.items()}
    book = markets.book
    if book.last_listing_round == game.turn:
        return
    book.food.clear()
    book.food_turn = game.turn
    markets.advance_agreements()
    for order in list(book.orders):
        # Release this order's hold only. The remaining orders stay funded.
        book.orders.remove(order)
        cargo = order.cargo
        city = markets.cities.get(cargo.destination)
        if city is not None and city.owner == cargo.buyer:
            offers = markets.food_options(city, sponsor=order.sponsor,
                                          sell=order.sponsor == cargo.seller and cargo.seller != cargo.buyer,
                                          broker=cargo.brokered and order.sponsor == cargo.market_owner,
                                          manual=order.sponsor == cargo.buyer)
            shipment = next((offer for offer in offers if offer.cargo == cargo
                             and offer.price.buyer_cost <= order.price_limit
                             and (not cargo.brokered or offer.price.seller_price <= order.wholesale_limit)), None)
            if shipment is not None:
                markets.settle(shipment, sign_food=True)
                continue
        book.record(game.turn, {order.sponsor}, 'A food order expired when its price or supply changed.')
    from .harbor_order_book import clear_listings
    clear_listings(markets)
    if not markets.markets:
        return
    from .harbor_credit import credit_options, fund_credit
    from .harbor_recruitment import recruit_for_ai
    owners = [owner for owner in markets.city_lists
              if not game.is_human_controlled(game.players[owner]) and not game.players[owner].defeated]
    Random(game.seed ^ (game.turn << 11)).shuffle(owners)
    for owner in owners:
        if owner in book.merchants:
            quotes = credit_options(markets, owner)
            if quotes:
                fund_credit(markets, quotes[0])
            recruit_for_ai(markets, owner)
