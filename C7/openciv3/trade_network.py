"""Resource routes across roads, harbors, and airports."""
from collections import Counter, deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .building_rules import BuildingEffect
from .cities import City
from .hydrology import is_water, land_strip
from .recurring_deals import DealDirection, DealKind, RecurringDeal
from .rules import ResourceKind, TechnologyEffect
from .unit_rules import UnitDomain
from .world import Overlay

if TYPE_CHECKING:
    from .game_state import GameState

Point = tuple[int, int]
ResourceAgreement = tuple[int, int, int, int, int]  # Start, seller, buyer, resource, end.


@dataclass
class TradeNetworkSegment:
    network_id: int = -1
    tiles: set[Point] = field(default_factory=set)
    resource_counts: dict[int, int] = field(default_factory=dict)
    has_airport: bool = False


@dataclass
class TradeNetwork:
    game: "GameState"
    owner: int | None = None
    trade_with: int | None = None
    segments: dict[int, dict[int, TradeNetworkSegment]] = field(default_factory=dict)
    _routed_deals: Counter[ResourceAgreement] = field(default_factory=Counter)
    _delivered_deals: Counter[ResourceAgreement] = field(default_factory=Counter)
    _domestic_stock: dict[int, Counter[int]] = field(default_factory=dict)
    _resource_indexes: dict[str, int] = field(default_factory=dict)
    _embargoes: set[tuple[int, int]] = field(default_factory=set)
    _capitals: dict[int, TradeNetworkSegment] = field(default_factory=dict)

    def __post_init__(self) -> None:
        game = self.game
        self._resource_indexes = {key.casefold(): index for index, item in enumerate(game.scenario.rules.resources)
                                  for key in (item.name, item.civilopedia_entry) if key}
        owners = {city.id: city.owner for city in game.cities}
        center_owners = {(city.x, city.y): city.owner for city in game.cities}
        colonies = game.scenario.colony_owners(game.world)
        rules = game.scenario.rules
        routes = Overlay.ROAD | Overlay.RAILROAD
        requested = {player.civilization for player in game.players} if self.owner is None else {self.owner}
        if self.trade_with is not None:
            requested.add(self.trade_with)
        self._embargoes = game.diplomacy.active_trade_embargoes(game.turn)
        deals = [(left, right, deal)
                 for (left, right), relationship in game.diplomacy.relationships.items()
                 if not game.diplomacy.at_war(left, right) and not self.embargoed(left, right)
                 for deal in relationship.deals
                 if deal.kind in (DealKind.RESOURCE_PER_TURN, DealKind.LUXURY_PER_TURN)
                 and deal.start <= game.turn < deal.end]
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
            networks: dict[int, TradeNetworkSegment] = {}
            seen: set[Point] = set()
            centers = cities_by_owner.get(player.civilization, {})
            if not centers:
                continue
            rivals = {other.civilization for other in game.players
                      if game.diplomacy.at_war(player.civilization, other.civilization)}
            ports: set[Point] = set()
            airports: set[Point] = set()
            for point, city in centers.items():
                for item in city.buildings:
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
            for city in centers.values():
                if city.id in networks:
                    continue
                segment = TradeNetworkSegment(network_id=city.id)
                networks[city.id] = segment
                center = game.world.tile_at(city.x, city.y)
                if center is None:
                    raise ValueError(f"City {city.id} has no map tile")
                pending = deque([center])
                seen.add((center.x, center.y))
                while pending:
                    tile = pending.popleft()
                    point = (tile.x, tile.y)
                    segment.tiles.add(point)
                    owner_city = game.ownership.get(point)
                    controlling_player = owners[owner_city] if owner_city is not None else colonies.get(point)
                    if tile.resource >= 0 and controlling_player == player.civilization:
                        segment.resource_counts[tile.resource] = segment.resource_counts.get(tile.resource, 0) + 1
                    if point in centers:
                        networks[centers[point].id] = segment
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
                            connected = bool(neighbor.overlays & routes or (tile.overlays & routes and position in centers))
                        if connected:
                            seen.add(position)
                            pending.append(neighbor)
            self.segments[player.civilization] = networks
        self._capitals = {city.owner: self.segments[city.owner][city.id] for city in game.cities
                          if city.capital and city.owner in self.segments}
        self._apply_resource_deals(deals)
        for partner in self.segments.keys() - requested:
            del self.segments[partner]

    def _apply_resource_deals(self, deals: list[tuple[int, int, RecurringDeal]]) -> None:
        if not deals:
            return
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
        stock = {owner: Counter(segment.resource_counts) for owner, segment in capitals.items()}
        self._domestic_stock = stock
        self._routed_deals = inbound | outbound
        for key, copies in sorted(self._routed_deals.items()):
            _, seller, buyer, resource, _ = key
            amount = min(copies, stock[seller][resource]) if self._known(seller, resource) else 0
            if not amount:
                continue
            self._delivered_deals[key] = amount
            seller_stock = stock[seller]
            seller_stock[resource] -= amount
            supplied = capitals[seller].resource_counts
            supplied[resource] -= amount
            if supplied[resource] == 0:
                del supplied[resource]
            received = capitals[buyer].resource_counts
            received[resource] = received.get(resource, 0) + amount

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
        if self.game.turn >= deal.end:
            return 'Expired'
        if self.embargoed(owner, partner):
            return 'Trade embargo'
        key = self._resource_agreement(owner, partner, deal)
        if key is None:
            return 'Resource unavailable'
        expected = self._routed_deals[key]
        if not expected:
            return 'Route interrupted'
        delivered = self._delivered_deals[key]
        if not delivered:
            return 'Supply unavailable'
        return 'Delivering' if delivered == expected else f'{delivered} of {expected} copies delivered'

    def exportable_resources(self, seller: int, buyer: int) -> set[int]:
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

    def resources_available(self, city: City) -> dict[int, int]:
        return {resource: count for resource, count in self.segments[city.owner][city.id].resource_counts.items()
                if self._known(city.owner, resource)}

    def luxury_count(self, city: City) -> int:
        """Count distinct luxury types, not the number of connected deposits."""
        return sum(self.game.scenario.rules.resources[resource].kind == ResourceKind.LUXURY
                   for resource in self.resources_available(city))

    def has_trade_access(self, point: Point, player: int, resource: int) -> bool:
        return self._known(player, resource) and any(
            point in segment.tiles and segment.resource_counts.get(resource, 0) > 0
            for segment in self.segments[player].values())

    def connected_to_capital(self, city: City) -> bool:
        # Legacy player.cities[0] is the reference city for this query.
        capital = next(other for other in self.game.cities if other.owner == city.owner)
        networks = self.segments[city.owner]
        return networks[city.id].network_id == networks[capital.id].network_id
