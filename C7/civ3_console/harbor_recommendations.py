"""Find useful purchases in the same catalogue the player can order from."""

from collections.abc import Iterator
from dataclasses import replace

from openciv3.cities import City
from openciv3.game_state import GameState
from openciv3.harbor_trade import HarborMarket, Shipment, point
from openciv3.harbor_trade_state import PurchaseAdvice
from openciv3.production_eligibility import can_build, can_train
from openciv3.trade_calculator import AGREEMENT_TURNS

from .harbor_quotes import _good, _name
from .harbor_shop import Listing, _identity, _venues, purchase_quotes

type ProductionGroup = tuple[tuple[tuple[str, str], ...], tuple[Shipment, ...]]


def _production_needs(market: HarborMarket, city: City) -> dict[tuple[int, ...], list[tuple[str, str, bool]]]:
    game, owner = market.game, city.owner
    rules = game.scenario.rules
    network = market.network(owner)
    available = network.resources_available(city)
    known = game.players[owner].known_technologies
    needs: dict[tuple[int, ...], list[tuple[str, str, bool]]] = {}

    def missing(resources: tuple[int, ...]) -> frozenset[int]:
        return frozenset(resource for resource in resources if resource >= 0 and not available.get(resource))

    for i, unit in enumerate(rules.units):
        if (unit.unproducible or owner not in unit.available_to or unit.population_cost >= city.size
                or (unit.prerequisite >= 0 and unit.prerequisite not in known)):
            continue
        extra = missing(unit.required_resources)
        if extra and can_train(game, city, i, network=network, extra_resources=extra):
            needs.setdefault(tuple(sorted(extra)), []).append((f'u{i}', unit.name, city.producing_unit == i))

    for i, building in enumerate(rules.buildings):
        if (building.population_cost >= city.size or building.required_advance >= 0 and building.required_advance not in known):
            continue
        extra = missing((building.required_resource1, building.required_resource2))
        if extra and can_build(game, city, i, network=network, hydro=market.hydro, extra_resources=extra):
            needs.setdefault(tuple(sorted(extra)), []).append((f'b{i}', building.name, city.producing_building == i))
    return needs


def _offer_line(market: HarborMarket, shipment: Shipment) -> str:
    cargo = shipment.cargo
    venue = market.markets[cargo.market].name
    delivery = market.cities[cargo.destination].name
    return (f'{_good(market, shipment)} from {_name(market, cargo.seller)} · {shipment.price.buyer_cost} gold'
            f' at {venue} · deliver to {delivery}.')


def _recommendation(market: HarborMarket, key: str, message: str, benefit: str,
                    shipments: list[Shipment]) -> PurchaseAdvice:
    first = shipments[0]
    cargo = first.cargo
    venue = market.markets[cargo.market]
    page = 'food' if cargo.resource is None else 'shop'
    token = _identity(market, cargo.buyer, venue, Listing('food' if page == 'food' else 'purchase', first))
    totals: dict[int, int] = {}
    for shipment in shipments:
        at = shipment.cargo.market
        totals[at] = totals.get(at, 0) + shipment.price.buyer_cost
    detail = [benefit, *(_offer_line(market, q) for q in shipments)]
    for at, total in totals.items():
        name = market.markets[at].name
        available = market.book.available(cargo.buyer, at)
        if total and not market.book.opened(cargo.buyer, at):
            detail.append(f'Make a sale or obtain local credit at {name} to fund this purchase.')
        elif total > available:
            detail.append(f'{name} needs {total - available} more available gold.')
    return PurchaseAdvice(0, market.game.turn, key, venue.id, cargo.destination, page, token,
                          sum(totals.values()), message, '\n'.join(detail))


def _growth_turns(balance: int, target: int, surplus: int) -> int | None:
    if balance >= target:
        return 1
    return 1 + (target - balance + surplus - 1) // surplus if surplus > 0 else None


def _food_advice(market: HarborMarket, city: City, quotes: list[Shipment]) -> PurchaseAdvice | None:
    wanted, balance, target = market.food_wanted(city)
    if not quotes or not wanted or city.disorder:
        return None
    # A recurring delivery clears before discretionary orders. Allow for the
    # quantities it can already supply with today's routes, stock and funds.
    scheduled = 0
    cash: dict[int, int] = {}
    stock: dict[int, int] = {}
    for agreement in market.book.food_agreements:
        cargo = agreement.cargo
        if (cargo.destination, cargo.buyer) != (city.id, city.owner) or agreement.expires <= market.game.turn:
            continue
        source = market.cities.get(cargo.source_city if cargo.source_city is not None else -1)
        freight = market._freight(cargo)
        if source is None or freight is None:
            continue
        supply = stock.get(source.id, market.exportable_food(source))
        funds = cash.get(cargo.market, market.book.available(city.owner, cargo.market))
        if (cargo.quantity <= min(wanted - scheduled, supply) and agreement.price.buyer_cost <= funds
                and market.funded(Shipment(cargo, agreement.price, freight, market.game.turn))):
            scheduled += cargo.quantity
            stock[source.id] = supply - cargo.quantity
            cash[cargo.market] = funds - agreement.price.buyer_cost
    balance += scheduled
    surplus = market.food(city).surplus
    before = _growth_turns(balance, target, surplus)
    candidates = [(after, quote) for quote in quotes if quote.cargo.quantity <= wanted - scheduled
                  and (after := _growth_turns(balance + quote.cargo.quantity, target, surplus)) is not None
                  and (before is None or after < before)]
    if not candidates:
        return None
    after, quote = min(candidates, key=lambda row: (row[0], row[1].rank(), row[1].cargo.quantity))
    place = market.markets[quote.cargo.market].name
    growth = 'next harvest' if after == 1 else f'in {after} harvests'
    if before is None:
        impact = f'{city.name} can grow {growth}. Growth is currently stalled at this food surplus.'
    else:
        impact = f'{city.name} can grow {growth} instead of in {before} harvests at current yields.'
    message = f'Buy {_good(market, quote)} for {city.name} at {place} for {quote.price.buyer_cost} gold to grow {growth}.'
    return _recommendation(market, f'food:{city.id}:{city.size}', message, impact, [quote])


def _recommendations(market: HarborMarket, owner: int) -> Iterator[PurchaseAdvice]:
    venues = {venue.id for venue in _venues(market, owner)}
    if not venues:
        return
    cities = market.city_lists.get(owner, [])
    quotes: dict[tuple[int, int | None], list[Shipment]] = {}

    def offers(city: City, resource: int | None) -> list[Shipment]:
        key = city.id, resource
        if key not in quotes:
            quotes[key] = [q for q in purchase_quotes(market, city, resource)
                           if q.cargo.market in venues and (not q.cargo.brokered or
                               market.book.available(q.cargo.market_owner, q.cargo.market) >= q.price.seller_price)]
        return quotes[key]

    market.refresh_leases()
    groups: dict[ProductionGroup, list[City]] = {}
    waiting: set[ProductionGroup] = set()
    food_advice: list[PurchaseAdvice] = []
    for city in cities:
        needs = _production_needs(market, city)
        if needs:
            linked = [site for site in cities
                      if market.routes.delivery(owner, point(site), point(city), domestic=True) is not None]
            for resources, projects in needs.items():
                choices = [[q for site in linked for q in offers(site, good)] for good in resources]
                if not all(choices):
                    continue
                group = (tuple(sorted((i, name) for i, name, _ in projects)),
                         tuple(min(quotes, key=Shipment.rank) for quotes in choices))
                groups.setdefault(group, []).append(city)
                if any(queued for _, _, queued in projects):
                    waiting.add(group)
        if not city.disorder and city in market.ports.get(owner, ()):
            food = _food_advice(market, city, offers(city, None))
            if food is not None:
                food_advice.append(food)

    yield from sorted(food_advice, key=lambda row: -row.destination)
    for group in sorted(groups, key=lambda group: group in waiting):
        unlocked, shipments = group
        beneficiaries = groups[group]
        towns = ' and '.join(city.name for city in beneficiaries[:2])
        if len(beneficiaries) > 2:
            towns += f' and {len(beneficiaries) - 2} more'
        names = ', '.join(name for _, name in unlocked)
        places = list(dict.fromkeys(market.markets[q.cargo.market].name for q in shipments))
        goods = ' + '.join(_good(market, q) for q in shipments)
        total = sum(q.price.buyer_cost for q in shipments)
        message = f'Lease {goods} to unlock {names} in {towns}. {" / ".join(places)} · {total} gold.'
        benefit = f'Unlocks {names} in {towns} for the {AGREEMENT_TURNS}-turn lease.'
        key = f'production:{sorted(city.id for city in beneficiaries)}:{[i for i, _ in unlocked]}:'
        key += str([q.cargo.resource for q in shipments])
        yield _recommendation(market, key, message, benefit, list(shipments))


def refresh_purchase_advice(game: GameState) -> list[PurchaseAdvice]:
    book = game.harbor_trade
    if book is None:
        return []
    previous = {row.key: row for row in book.purchase_advice}
    current: list[PurchaseAdvice] = []
    arrivals: list[PurchaseAdvice] = []
    for row in _recommendations(HarborMarket(game), game.human_player):
        if row.key in previous:
            old = previous[row.key]
            row = replace(row, id=old.id, turn=old.turn)
        else:
            row = replace(row, id=book.next_event_id)
            book.next_event_id += 1
            arrivals.append(row)
        current.append(row)
    book.purchase_advice = current
    return arrivals
