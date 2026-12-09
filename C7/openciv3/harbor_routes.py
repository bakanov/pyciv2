"""Market freight over live roads, navigable water and active harbors."""

from heapq import heappop, heappush
from enum import IntEnum

from .building_effects import effective_buildings
from .building_rules import Building, BuildingEffect, is_trade_harbor
from .cities import City
from .game_state import GameState
from .harbor_trade_state import Point
from .hydrology import is_water, land_strip
from .rules import TechnologyEffect
from .trade_calculator import Freight
from .unit_rules import UnitDomain
from .world import LAND_ROUTES, Overlay


MAX_OFF_ROAD_STEPS = 2


def is_market(building: Building) -> bool:
    return (bool(building.effects & BuildingEffect.INCREASES_LUXURY_TRADE)
            or building.civilopedia_entry.casefold() == 'bldg_marketplace'
            or building.name.casefold() in ('market', 'marketplace'))


def is_harbor(building: Building) -> bool:
    return bool(building.effects & BuildingEffect.ALLOWS_WATER_TRADE)


def _city_trade_buildings(game: GameState, city: City) -> tuple[bool, bool, bool]:
    rules = game.scenario.rules
    known = game.players[city.owner].known_technologies
    active = [rules.buildings[item.building]
              for item in effective_buildings(city, game.cities, game.players, game.world, rules)
              if rules.buildings[item.building].rendered_obsolete_by not in known]
    return any(map(is_market, active)), any(map(is_harbor, active)), any(map(is_trade_harbor, active))


def active_trade_buildings(game: GameState, city: City) -> tuple[bool, bool]:
    market, harbor, _ = _city_trade_buildings(game, city)
    return market, harbor


class SeaFreight(IntEnum):
    REGULAR = 0
    FROM_TRADE_HARBOR = 1
    TO_TRADE_HARBOR = 2


class HarborRoutes:
    def __init__(self, game: GameState) -> None:
        self.game = game
        self.world = game.world
        self.cities = {city.id: city for city in game.cities if city.size and city.owner > 0}
        self.centers = {(city.x, city.y): city.owner for city in self.cities.values()}
        self._owners = {point: self.cities[city].owner for point, city in game.ownership.items() if city in self.cities}
        self._owners.update(self.centers)
        self.markets: list[City] = []
        self.ports: dict[Point, int] = {}
        self.trade_ports: set[Point] = set()
        for city in self.cities.values():
            market, port, trade_port = _city_trade_buildings(game, city)
            if market:
                self.markets.append(city)
            if port:
                self.ports[city.x, city.y] = city.owner
                if trade_port:
                    self.trade_ports.add((city.x, city.y))
        self.embargoes = game.diplomacy.active_trade_embargoes(game.turn)
        self._blocked: dict[int, set[Point]] = {}
        self._depths: dict[int, set[int]] = {}
        self._passage: dict[int, frozenset[int]] = {}
        # Many markets reuse the same roads and lanes. Materialize each tile's
        # outgoing edges once per carrier, keeping diplomacy and port tolls local
        # to this snapshot. Only city and deposit freight is needed by shipments.
        self._paths: dict[tuple[int, Point, bool, frozenset[int]], dict[Point, Freight]] = {}
        self._border_paths: dict[tuple[int, Point, bool, frozenset[int]], dict[Point, Freight]] = {}
        self._edges: dict[tuple[int, bool], dict[Point, list[tuple[Point, Freight, int | None]]]] = {}
        self._terminals: set[Point] | None = None

    def restricted(self, left: int, right: int) -> bool:
        diplomacy = self.game.diplomacy
        return (diplomacy.at_war(left, right) or diplomacy.at_war(right, left)
                or (min(left, right), max(left, right)) in self.embargoes)

    def can_deal(self, left: int, right: int) -> bool:
        diplomacy = self.game.diplomacy
        if self.game.players[left].defeated or self.game.players[right].defeated:
            return False
        return left == right or (not self.restricted(left, right) and (
            right in self.game.players[left].contacts or diplomacy.locked_peace(left, right)))

    def _water_access(self, carrier: int) -> tuple[set[int], set[Point]]:
        if carrier not in self._depths:
            rules = self.game.scenario.rules
            water = {11}
            for tech in self.game.players[carrier].known_technologies:
                if 0 <= tech < len(rules.technologies):
                    effects = rules.technologies[tech].effects
                    if effects & TechnologyEffect.SEA_TRADE:
                        water.add(12)
                    if effects & TechnologyEffect.OCEAN_TRADE:
                        water.add(13)
            self._depths[carrier] = water
            self._blocked[carrier] = {(u.x, u.y) for u in self.game.units
                                      if u.hit_points > 0 and u.transported_by is None
                                      and self.game.diplomacy.at_war(carrier, u.owner)
                                      and rules.units[u.prototype].domain == UnitDomain.SEA}
        return self._depths[carrier], self._blocked[carrier]

    def open_port(self, city: City) -> bool:
        point = city.x, city.y
        if self.ports.get(point) != city.owner:
            return False
        tile = self.world.tile_at(*point)
        if tile is None:
            return False
        depths, blocked = self._water_access(city.owner)
        return any(other.base_terrain in depths and (other.x, other.y) not in blocked
                   for other in self.world.neighbors(tile))

    def owner_at(self, location: Point) -> int | None:
        return self._owners.get(location)

    def delivery(self, carrier: int, source: Point, destination: Point, *, domestic: bool = False,
                 to_border: bool = False) -> Freight | None:
        if source == destination:
            return Freight()
        if self._terminals is None:
            self._terminals = set(self.centers)
            self._terminals.update((t.x, t.y) for t in self.world.tiles if t.resource >= 0)
        if carrier not in self._passage:
            self._passage[carrier] = self.game.diplomacy.passage_grants(carrier, self.game.turn)
        # A leg can enter its own parties' territory to load or deliver. Any
        # other landowner needs to grant passage to the carrier of this leg.
        permitted = {carrier}
        if not domestic:
            permitted.update(self._passage[carrier])
            for point in (source, destination):
                tile = self.world.tile_at(*point)
                if tile is not None and not is_water(tile) and (owner := self.owner_at(point)) is not None:
                    permitted.add(owner)
            permitted = {owner for owner in permitted if not self.restricted(carrier, owner)}
        land_access = frozenset(permitted)
        if source not in self._terminals:
            # Arbitrary road tiles can still be queried by callers.
            route, border = self._search(carrier, destination, domestic, land_access, {source})
            return (border if to_border else route).get(source)
        key = carrier, destination, domestic, land_access
        if key not in self._paths:
            self._paths[key], self._border_paths[key] = self._search(
                carrier, destination, domestic, land_access, self._terminals)
        return (self._border_paths if to_border else self._paths)[key].get(source)

    def _search(self, carrier: int, destination: Point, domestic: bool, land_access: frozenset[int],
                targets: set[Point]) -> tuple[dict[Point, Freight], dict[Point, Freight]]:
        """Search outward from the destination across symmetric market links."""
        world = self.world
        depths, blocked = self._water_access(carrier)
        known_ports = {point: owner for point, owner in self.ports.items()
                       if self.can_deal(carrier, owner) and (not domestic or owner == carrier)}
        trade_ports = self.trade_ports.intersection(known_ports)
        edges = self._edges.setdefault((carrier, domestic), {})
        road, paved, rail = Freight(roads=1), Freight(cobblestone=1), Freight(rail=1)
        trail = Freight(off_road=1)
        improved_routes = Overlay.COBBLESTONE_ROAD | Overlay.RAILROAD
        terrains = self.game.scenario.rules.terrains
        water, cheap_water = Freight(water=1), Freight(water=1, discounted_water=1)
        port_legs = {(own, into_water): Freight(water=int(into_water), domestic_ports=int(own),
                                                foreign_ports=int(not own))
                     for own in (False, True) for into_water in (False, True)}
        cheap_departures = {own: Freight(water=1, discounted_water=1, domestic_ports=int(own),
                                         foreign_ports=int(not own)) for own in (False, True)}
        root = world.tile_at(*destination)
        root_owner = self.owner_at(destination)
        if root is None or (not is_water(root) and root_owner is not None and root_owner not in land_access):
            return {}, {}

        def neighbors(point: Point) -> list[tuple[Point, Freight, int | None]]:
            result = []
            here = world.tile_at(*point)
            if here is None:
                return []
            here_water = is_water(here)
            if not here_water and terrains[here.overlay_terrain].impassable:
                return []
            here_road = bool(here.overlays & LAND_ROUTES or point in self.centers)
            for other in world.neighbors(here):
                neighbor = other.x, other.y
                other_water = is_water(other)
                if other_water:
                    if neighbor in blocked or other.base_terrain not in depths:
                        continue
                elif terrains[other.overlay_terrain].impassable:
                    continue
                if here_water and other_water:
                    if land_strip(world, here, other):
                        continue
                    leg = water
                elif here_water or other_water:
                    port = known_ports.get(neighbor if here_water else point)
                    if port is None:
                        continue
                    leg = port_legs[port == carrier, other_water]
                else:
                    if not here_road or not (other.overlays & LAND_ROUTES or neighbor in self.centers):
                        leg = trail
                    elif here.overlays & other.overlays & Overlay.RAILROAD:
                        leg = rail
                    elif here.overlays & improved_routes and other.overlays & improved_routes:
                        leg = paved
                    else:
                        leg = road
                result.append((neighbor, leg, None if other_water else self.owner_at(neighbor)))
            return result

        def rates(point: Point, neighbor: Point, leg: Freight, rate: SeaFreight) -> tuple[tuple[SeaFreight, Freight], ...]:
            if leg.domestic_ports or leg.foreign_ports:
                if leg.water and trade_ports:
                    # The search runs from the destination toward the supplier. A
                    # discounted voyage must connect to a Trade Harbor at one end.
                    discount = SeaFreight.FROM_TRADE_HARBOR if point in trade_ports else SeaFreight.TO_TRADE_HARBOR
                    return ((SeaFreight.REGULAR, leg), (discount, cheap_departures[bool(leg.domestic_ports)]))
                if rate is SeaFreight.TO_TRADE_HARBOR and neighbor not in trade_ports:
                    return ()
                return ((SeaFreight.REGULAR, leg),)
            return ((rate, cheap_water if leg.water and rate is not SeaFreight.REGULAR else leg),)

        start = (destination, SeaFreight.REGULAR, 0)
        paths = {start: Freight()}
        border = {start: Freight()}
        weights = {start: 0}
        queue = [(0, start)]
        result: dict[Point, Freight] = {}
        border_result: dict[Point, Freight] = {}
        while queue:
            cost, node = heappop(queue)
            if weights[node] != cost:
                continue
            point, rate, off_road = node
            if rate is SeaFreight.REGULAR and point in targets and point not in result:
                result[point] = paths[node]
                border_result[point] = border[node]
                if len(result) == len(targets):
                    break
            if point not in edges:
                edges[point] = neighbors(point)
            for neighbor, leg, owner in edges[point]:
                next_off_road = off_road + leg.off_road
                if (owner is not None and owner not in land_access) or next_off_road > MAX_OFF_ROAD_STEPS:
                    continue
                for next_rate, charged in rates(point, neighbor, leg, rate):
                    after = cost + charged.weight
                    if any(weights.get((neighbor, next_rate, used), after + 1) <= after
                           for used in range(next_off_road + 1)):
                        continue
                    next_node = (neighbor, next_rate, next_off_road)
                    paths[next_node] = paths[node] + charged
                    border[next_node] = Freight() if owner == carrier else border[node] + charged
                    weights[next_node] = after
                    heappush(queue, (after, next_node))
        return result, border_result
