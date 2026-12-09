"""Resource routes across roads, harbors, and airports."""
from collections import Counter, deque
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from .building_effects import effective_buildings
from .building_rules import BuildingEffect
from .cities import City
from .hydrology import is_water, land_strip
from .recurring_deals import DealDirection, DealKind, RecurringDeal
from .rules import ResourceKind, TechnologyEffect
from .unit_rules import UnitDomain
from .world import LAND_ROUTES, WorldMap

if TYPE_CHECKING:
    from .game_state import GameState

Point = tuple[int, int]
ResourceAgreement = tuple[int, int, int, int, int]  # Start, seller, buyer, resource, end.


def _same_route_layout(previous: WorldMap, current: WorldMap) -> bool:
    if (previous.width, previous.height, previous.wrap_x, previous.wrap_y, len(previous.tiles)) != (
            current.width, current.height, current.wrap_x, current.wrap_y, len(current.tiles)):
        return False
    return all(
        before is after or (
            (before.x, before.y, before.base_terrain, before.resource) ==
            (after.x, after.y, after.base_terrain, after.resource)
            and bool(before.overlays & LAND_ROUTES) == bool(after.overlays & LAND_ROUTES)
        )
        for before, after in zip(previous.tiles, current.tiles, strict=True)
    )


@dataclass
class TradeNetworkSegment:
    network_id: int = -1
    tiles: frozenset[Point] = frozenset()
    resource_counts: dict[int, int] = field(default_factory=dict)
    has_airport: bool = False


@dataclass(frozen=True)
class _TradeRouteConditions:
    cities: tuple[tuple[Point, int], ...]
    rivals: frozenset[int]
    ports: frozenset[Point]
    airports: frozenset[Point]
    water_types: frozenset[int]
    blocked_water: frozenset[Point]


@dataclass
class TradeRouteCache:
    """Keep the physical components while their map and route inputs match."""
    world: WorldMap | None = None
    ownership: dict[Point, int] = field(default_factory=dict)
    city_owners: dict[int, int] = field(default_factory=dict)
    center_owners: dict[Point, int] = field(default_factory=dict)
    colonies: dict[Point, int] = field(default_factory=dict)
    routes: dict[tuple[int, bool], tuple[_TradeRouteConditions, dict[int, TradeNetworkSegment]]] = field(default_factory=dict)

    # New token whenever roads, cargo deposits, claims or city positions change.
    layout_token: object = field(default_factory=object, repr=False, compare=False)

    def update_map(self, world: WorldMap, ownership: dict[Point, int], city_owners: dict[int, int],
                   center_owners: dict[Point, int], colonies: dict[Point, int]) -> None:
        previous = self.world
        if (ownership == self.ownership and city_owners == self.city_owners
                and center_owners == self.center_owners and colonies == self.colonies
                and previous is not None and (world == previous or _same_route_layout(previous, world))):
            self.world = world
            return
        self.world = world
        self.ownership = ownership.copy()
        self.city_owners = city_owners
        self.center_owners = center_owners
        self.colonies = colonies
        self.routes.clear()
        self.layout_token = object()


def _copy_segments(networks: dict[int, TradeNetworkSegment]) -> dict[int, TradeNetworkSegment]:
    # Delivery allocates from a fresh copy of the physical resource counts.
    copies: dict[int, TradeNetworkSegment] = {}
    for segment in networks.values():
        if segment.network_id not in copies:
            copies[segment.network_id] = replace(segment, resource_counts=segment.resource_counts.copy())
    return {city: copies[segment.network_id] for city, segment in networks.items()}


@dataclass
class TradeNetwork:
    game: "GameState"
    owner: int | None = None
    trade_with: int | None = None
    segments: dict[int, dict[int, TradeNetworkSegment]] = field(default_factory=dict)
    _routed_deals: Counter[ResourceAgreement] = field(default_factory=Counter)
    _delivered_deals: Counter[ResourceAgreement] = field(default_factory=Counter)
    _domestic_stock: dict[int, dict[int, int]] = field(default_factory=dict)
    _resource_indexes: dict[str, int] = field(default_factory=dict)
    _embargoes: set[tuple[int, int]] = field(default_factory=set)
    _capitals: dict[int, TradeNetworkSegment] = field(default_factory=dict)

    _checked_leases: bool = field(default=False, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        game = self.game
        self._resource_indexes = {key.casefold(): index for index, item in enumerate(game.scenario.rules.resources)
                                  for key in (item.name, item.civilopedia_entry) if key}
        owners = {city.id: city.owner for city in game.cities}
        center_owners = {(city.x, city.y): city.owner for city in game.cities}
        colonies = game.scenario.colony_owners(game.world)
        cache = game.trade_route_cache
        cache.update_map(game.world, game.ownership, owners, center_owners, colonies)
        rules = game.scenario.rules
        trade_buildings = {index for index, building in enumerate(rules.buildings)
                           if building.effects & (BuildingEffect.ALLOWS_WATER_TRADE | BuildingEffect.ALLOWS_AIR_TRADE)}
        trade_wonders = {index for index, building in enumerate(rules.buildings)
                         if building.effects & BuildingEffect.WONDER
                         and (building.gain_in_every_city in trade_buildings
                              or building.gain_in_every_city_on_continent in trade_buildings)}
        requested = {player.civilization for player in game.players} if self.owner is None else {self.owner}
        if self.trade_with is not None:
            requested.add(self.trade_with)
        self._embargoes = game.diplomacy.active_trade_embargoes(game.turn)
        deals = [(left, right, deal)
                 for (left, right), relationship in game.diplomacy.relationships.items()
                 if not game.diplomacy.at_war(left, right) and not self.embargoed(left, right)
                 for deal in relationship.deals
                 if deal.kind in (DealKind.RESOURCE_PER_TURN, DealKind.LUXURY_PER_TURN)
                 and deal.is_active(game.turn, locked_peace=game.diplomacy.locked_peace(left, right))]
        if game.harbor_trade is not None:
            deals.clear()
        trading = {party for left, right, _ in deals for party in (left, right)}
        if requested.isdisjoint(trading):
            deals.clear()
            trading.clear()
        if self.trade_with is not None:
            trading.update(requested)
        cities_by_owner: dict[int, dict[Point, City]] = {}
        for city in game.cities:
            cities_by_owner.setdefault(city.owner, {})[city.x, city.y] = city
        for player in game.players:
            if player.civilization not in requested and player.civilization not in trading:
                continue
            centers = cities_by_owner.get(player.civilization, {})
            if not centers:
                continue
            rivals = {other.civilization for other in game.players
                      if game.diplomacy.at_war(player.civilization, other.civilization)}
            ports: set[Point] = set()
            airports: set[Point] = set()
            wonder_cities = [city for city in centers.values()
                             if any(item.building in trade_wonders for item in city.buildings)] if trade_wonders else []
            for point, city in centers.items():
                buildings = (effective_buildings(city, wonder_cities, game.players, game.world, rules)
                             if wonder_cities else city.buildings)
                for item in buildings:
                    building = rules.buildings[item.building]
                    if building.rendered_obsolete_by in player.known_technologies:
                        continue
                    if building.effects & BuildingEffect.ALLOWS_WATER_TRADE:
                        ports.add(point)
                    if building.effects & BuildingEffect.ALLOWS_AIR_TRADE:
                        airports.add(point)
            water_types: set[int] = set()
            blocked_water: set[Point] = set()
            if len(ports) > 1 or (ports and player.civilization in trading):
                water_types.add(11)
                for tech in player.known_technologies:
                    if 0 <= tech < len(rules.technologies):
                        effects = rules.technologies[tech].effects
                        if effects & TechnologyEffect.SEA_TRADE:
                            water_types.add(12)
                        if effects & TechnologyEffect.OCEAN_TRADE:
                            water_types.add(13)
                blocked_water = {(unit.x, unit.y) for unit in game.units if unit.owner in rivals
                                 and unit.transported_by is None and unit.hit_points > 0
                                 and rules.units[unit.prototype].domain == UnitDomain.SEA}
            conditions = _TradeRouteConditions(
                tuple((point, city.id) for point, city in centers.items()),
                frozenset(rivals), frozenset(ports), frozenset(airports), frozenset(water_types),
                frozenset(blocked_water),
            )
            key = player.civilization, bool(water_types)
            cached = cache.routes.get(key)
            if cached is not None and cached[0] == conditions:
                self.segments[player.civilization] = _copy_segments(cached[1])
                continue
            networks: dict[int, TradeNetworkSegment] = {}
            seen: set[Point] = set()
            for city in centers.values():
                if city.id in networks:
                    continue
                segment = TradeNetworkSegment(network_id=city.id)
                connected_cities = [city.id]
                tiles: set[Point] = set()
                center = game.world.tile_at(city.x, city.y)
                if center is None:
                    raise ValueError(f"City {city.id} has no map tile")
                pending = deque([center])
                seen.add((center.x, center.y))
                while pending:
                    tile = pending.popleft()
                    point = (tile.x, tile.y)
                    tiles.add(point)
                    owner_city = game.ownership.get(point)
                    controlling_player = owners[owner_city] if owner_city is not None else colonies.get(point)
                    if tile.resource >= 0 and controlling_player == player.civilization:
                        segment.resource_counts[tile.resource] = segment.resource_counts.get(tile.resource, 0) + 1
                    if point in centers:
                        connected_cities.append(centers[point].id)
                    if point in airports:
                        segment.has_airport = True
                        for airport in sorted(airports - seen):
                            destination = game.world.tile_at(*airport)
                            assert destination is not None
                            seen.add(airport)
                            pending.append(destination)
                        airports.clear()
                    for neighbor in game.world.neighbors(tile):
                        position = (neighbor.x, neighbor.y)
                        if position in seen:
                            continue
                        claim = game.ownership.get(position)
                        territory = owners[claim] if claim is not None else center_owners.get(position)
                        if territory in rivals or position in blocked_water:
                            continue
                        # A road can meet an owned city at either end. Two
                        # bare city centers alone do not form a trade route.
                        connected = False
                        if is_water(tile):
                            connected = position in ports or (
                                neighbor.base_terrain in water_types and not land_strip(game.world, tile, neighbor))
                        elif is_water(neighbor):
                            connected = point in ports and neighbor.base_terrain in water_types
                        else:
                            connected = bool(neighbor.overlays & LAND_ROUTES
                                             or (tile.overlays & LAND_ROUTES and position in centers))
                        if connected:
                            seen.add(position)
                            pending.append(neighbor)
                segment.tiles = frozenset(tiles)
                for city_id in connected_cities:
                    networks[city_id] = segment
            cache.routes[key] = conditions, networks
            self.segments[player.civilization] = _copy_segments(networks)
        self._capitals = {}
        for owner, networks in self.segments.items():
            cities = list(cities_by_owner[owner].values())
            capital = next((city for city in cities if city.capital), None)
            # Some original scenarios place cities without marking a capital.
            if capital is None:
                capital = cities[0]
            self._capitals[owner] = networks[capital.id]
        if deals:
            self = self._apply_resource_deals(deals)
            # A delivery updates the whole capital component, including other cities on it.
            self.segments = {
                owner: {
                    city: self._capitals[owner] if segment.network_id == self._capitals[owner].network_id else segment
                    for city, segment in networks.items()
                }
                for owner, networks in self.segments.items() if owner in requested
            }

    def _apply_resource_deals(self, deals: list[tuple[int, int, RecurringDeal]]) -> "TradeNetwork":
        game = self.game
        capitals = self._capitals
        inbound: Counter[ResourceAgreement] = Counter()
        outbound: Counter[ResourceAgreement] = Counter()
        for owner, partner, deal in deals:
            origin, destination = capitals.get(owner), capitals.get(partner)
            if (origin is None or destination is None
                    or not self._connected_segments(origin, destination)):
                continue
            key = self._resource_agreement(owner, partner, deal)
            if key is None:
                continue
            if deal.direction == DealDirection.INBOUND:
                inbound[key] += 1
            else:
                outbound[key] += 1
        # Each agreement can appear on both sides of an imported relationship.
        # Allocate only connected domestic stock, with older agreements first.
        stock = {owner: segment.resource_counts.copy() for owner, segment in capitals.items()}
        for key, count in outbound.items():
            inbound[key] = max(inbound.get(key, 0), count)
        self._routed_deals = inbound
        for key, copies in sorted(self._routed_deals.items()):
            _, seller, buyer, resource, _ = key
            amount = min(copies, stock[seller].get(resource, 0)) if self._known(seller, resource) else 0
            if not amount:
                continue
            self._delivered_deals[key] = amount
            seller_stock = stock[seller]
            seller_stock[resource] -= amount
            stock[seller] = seller_stock
            seller_capital = capitals[seller]
            supplied = seller_capital.resource_counts
            supplied[resource] -= amount
            if supplied[resource] == 0:
                del supplied[resource]
            seller_capital.resource_counts = supplied
            capitals[seller] = seller_capital
            buyer_capital = capitals[buyer]
            received = buyer_capital.resource_counts
            received[resource] = received.get(resource, 0) + amount
            buyer_capital.resource_counts = received
            capitals[buyer] = buyer_capital
        self._capitals = capitals
        self._domestic_stock = stock
        return self

    def _resource_agreement(self, owner: int, partner: int, deal: RecurringDeal) -> ResourceAgreement | None:
        resource = self._resource_indexes.get(deal.resource.casefold())
        if resource is None:
            return None
        actual = self.game.scenario.rules.resources[resource].kind
        expected = ResourceKind.LUXURY if deal.kind == DealKind.LUXURY_PER_TURN else ResourceKind.STRATEGIC
        if actual != expected:
            return None
        seller, buyer = (partner, owner) if deal.direction == DealDirection.INBOUND else (owner, partner)
        return deal.start, seller, buyer, resource, deal.end

    def embargoed(self, left: int, right: int) -> bool:
        return (min(left, right), max(left, right)) in self._embargoes

    def delivery_status(self, owner: int, partner: int, deal: RecurringDeal) -> str:
        if self.game.diplomacy.at_war(owner, partner):
            return 'At war'
        if deal.start > self.game.turn:
            return f'Starts on turn {deal.start}'
        if not deal.is_active(self.game.turn, locked_peace=self.game.diplomacy.locked_peace(owner, partner)):
            return 'Expired'
        if self.embargoed(owner, partner):
            return 'Trade embargo'
        key = self._resource_agreement(owner, partner, deal)
        if key is None:
            return 'Resource unavailable'
        expected = self._routed_deals.get(key, 0)
        if not expected:
            return 'Route interrupted'
        delivered = self._delivered_deals.get(key, 0)
        if not delivered:
            return 'Supply unavailable'
        return 'Delivering' if delivered == expected else f'{delivered} of {expected} copies delivered'

    def exportable_resources(self, seller: int, buyer: int) -> set[int]:
        if self.game.harbor_trade is not None:
            return set()
        source, target = self._capitals.get(seller), self._capitals.get(buyer)
        if (source is None or target is None or self.game.diplomacy.at_war(seller, buyer)
                or self.embargoed(seller, buyer) or not self._connected_segments(source, target)):
            return set()
        domestic = self._domestic_stock.get(seller, source.resource_counts)
        return {resource for resource, copies in domestic.items()
                if copies > 1 and not target.resource_counts.get(resource, 0)
                and self.game.scenario.rules.resources[resource].kind != ResourceKind.BONUS
                and self._known(seller, resource) and self._known(buyer, resource)}

    @staticmethod
    def _connected_segments(first: TradeNetworkSegment, second: TradeNetworkSegment) -> bool:
        return (first.has_airport and second.has_airport) or not first.tiles.isdisjoint(second.tiles)

    def _known(self, player: int, resource: int) -> bool:
        prerequisite = self.game.scenario.rules.resources[resource].prerequisite
        return prerequisite < 0 or prerequisite in self.game.players[player].known_technologies

    def _known_resources(self, owner: int, segment: TradeNetworkSegment) -> dict[int, int]:
        return {resource: count for resource, count in segment.resource_counts.items()
                if self._known(owner, resource)}

    def _live_lease_access(self) -> None:
        """Synchronize this fresh network snapshot with the paid cargo rights."""
        book = self.game.harbor_trade
        if book is None or (not book.leases and not book.vendor_leases and not book.warehouse) or self._checked_leases:
            return
        self._checked_leases = True
        game = self.game
        signature = (
            game.trade_route_cache.layout_token, game.turn,
            tuple((c.id, c.owner, c.size > 0, tuple(b.building for b in c.buildings)) for c in game.cities),
            tuple((p.civilization, p.defeated, frozenset(p.contacts), frozenset(p.known_technologies))
                  for p in game.players if p.included),
            frozenset(key for key, rel in game.diplomacy.relationships.items() if rel.at_war),
            frozenset(game.diplomacy.membership.items()), frozenset(self._embargoes),
            frozenset((u.owner, u.x, u.y) for u in game.units if u.hit_points > 0
                      and u.transported_by is None and game.scenario.rules.units[u.prototype].domain == UnitDomain.SEA),
        )
        if signature != book.layout_signature:
            from .harbor_trade import HarborMarket
            HarborMarket(game).refresh_leases()
            book.layout_signature = signature

    def resources_available(self, city: City) -> dict[int, int]:
        available = self._known_resources(city.owner, self.segments[city.owner][city.id])
        harbor = self.game.harbor_trade
        if harbor is not None:
            self._live_lease_access()
            for resource, change in harbor.stock.get((city.id, city.owner), {}).items():
                if self._known(city.owner, resource):
                    count = available.get(resource, 0) + change
                    if count > 0:
                        available[resource] = count
                    else:
                        available.pop(resource, None)
        return available

    def capital_resources(self, owner: int) -> dict[int, int]:
        if self.game.harbor_trade is not None:
            cities = [city for city in self.game.cities if city.owner == owner]
            capital = next((city for city in cities if city.capital), cities[0] if cities else None)
            return self.resources_available(capital) if capital is not None and owner in self.segments else {}
        segment = self._capitals.get(owner)
        return {} if segment is None else self._known_resources(owner, segment)

    def luxury_count(self, city: City) -> int:
        """Count distinct luxury types, not the number of connected deposits."""
        return sum(self.game.scenario.rules.resources[resource].kind == ResourceKind.LUXURY
                   for resource in self.resources_available(city))

    def has_trade_access(self, point: Point, player: int, resource: int) -> bool:
        return self._known(player, resource) and any(
            point in segment.tiles and segment.resource_counts.get(resource, 0) > 0
            for segment in self.segments.get(player, {}).values())

    def connected_to_capital(self, city: City) -> bool:
        city_network = self.segments[city.owner][city.id]
        return city_network.network_id == self._capitals[city.owner].network_id
