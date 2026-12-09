"""Translate one civilization's observations into a small land campaign."""
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from heapq import heappop, heappush
from itertools import combinations

from openciv3.building_rules import BuildingEffect
from openciv3.cities import City
from openciv3.diplomacy import grants_passage
from openciv3.game_state import GameState
from openciv3.hydrology import Hydrology, is_water, river_edges
from openciv3.inflows import Inflow
from openciv3.player_economy import player_commerce, requires_unit_support
from openciv3.production_cost import city_building_cost, city_unit_cost
from openciv3.recurring_deals import DealKind
from openciv3.rules import TechnologyEffect
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitOrder
from openciv3.worker_rules import is_worker_prototype
from openciv3.world import LAND_ROUTES, Overlay, Tile
from openciv3.world_grid import tiles_with_rank
from openciv3.yields import tile_yield
from strategy.grid_geometry import distance

Point = tuple[int, int]
SITE_LIMIT = 48
CONTACT_LIMIT = 5
ROUTE_LIMIT = 16


def point(item) -> Point:
    return item.x, item.y


def output(value) -> dict[str, int]:
    return {name: max(0, min(100, getattr(value, name))) for name in ('food', 'shields', 'commerce')}


def role(unit) -> str:
    if unit.orders & UnitOrder.BUILD_CITY:
        return 'settler'
    return 'worker' if is_worker_prototype(unit) else 'military'


class Survey:
    """Use current sight and remembered terrain, including for path searches."""

    def __init__(self, game: GameState, owner: int, *, route_limit: int = ROUTE_LIMIT):
        self.game = game
        self.owner = owner
        self.route_limit = route_limit
        self.knowledge = game.visibility[owner]
        self.cities = [city for city in game.cities if city.size and
                       (city.owner == owner or point(city) in self.knowledge.visible)]
        self.own = [city for city in self.cities if city.owner == owner]
        self.actual = self.knowledge.visible | {point(city) for city in self.own} | {
            resident.tile_worked for city in self.own for resident in city.residents if resident.tile_worked is not None}
        self.claims = {city.id: city.owner for city in self.cities}
        self._tiles: dict[Point, Tile | None] = {}
        self._edges: dict[Point, list[tuple[Point, int]]] = {}
        self._paths: dict[tuple[Point, frozenset[int]], dict[Point, int]] = {}

    def tile(self, position: Point) -> Tile | None:
        if position not in self._tiles:
            tile = self.game.world.tile_at(*position)
            if position not in self.actual:
                if tile is None or position not in self.knowledge.known_terrain:
                    tile = None
                else:
                    terrain = self.knowledge.known_terrain[position]
                    tile = replace(tile, base_terrain=terrain, overlay_terrain=terrain, resource=-1,
                                   overlays=self.knowledge.known_overlays.get(position, Overlay(0)))
            self._tiles[position] = tile
        return self._tiles[position]

    def territory(self, position: Point) -> int | None:
        if position in self.actual:
            return self.claims.get(self.game.ownership.get(position, -1))
        return None

    def land(self, position: Point) -> Tile | None:
        tile = self.tile(position)
        if tile is None or is_water(tile) or self.game.scenario.rules.terrains[tile.overlay_terrain].impassable:
            return None
        return tile

    def edges(self, position: Point) -> list[tuple[Point, int]]:
        if position not in self._edges:
            tile = self.land(position)
            rules = self.game.scenario.rules.terrains
            self._edges[position] = [] if tile is None else [
                (point(other), 1 if tile.overlays & LAND_ROUTES and other.overlays & LAND_ROUTES
                 else max(1, rules[other.overlay_terrain].movement_cost))
                for neighbor in self.game.world.neighbors(tile) if (other := self.land(point(neighbor))) is not None]
        return self._edges[position]

    def routes(self, start: Point, blocked: frozenset[int] = frozenset()) -> dict[Point, int]:
        key = start, blocked
        if key in self._paths:
            return self._paths[key]
        costs = {start: 0}
        frontier = [(0, start)]
        while frontier:
            cost, position = heappop(frontier)
            if cost != costs[position] or (position != start and self.territory(position) in blocked):
                continue
            for other, step in self.edges(position):
                total = cost + step
                if total <= self.route_limit and total < costs.get(other, self.route_limit + 1):
                    costs[other] = total
                    heappush(frontier, (total, other))
        self._paths[key] = costs
        return costs

    def destinations(self, city: City, *, reserved: Iterable[Point] = ()) -> list[Point]:
        game, owner = self.game, self.owner
        rules = game.scenario.rules
        occupied = {point(town) for town in self.cities} | set(reserved)
        origin = game.world.tile_at(city.x, city.y)
        if origin is None:
            return []
        player = game.players[owner]
        blocked = frozenset(self.claims.values()) - {owner} - game.diplomacy.passage_grants(owner, game.turn)
        options = []
        for position, cost in self.routes(point(city), blocked).items():
            tile = self.land(position)
            if (cost < 3 or tile is None or not rules.terrains[tile.overlay_terrain].allow_cities
                    or self.territory(position) not in (None, owner) or tile.overlays & Overlay.BARBARIAN_CAMP
                    or any(distance(game.world, tile, game.world.tile_at(*other)) <= 2 for other in occupied)):
                continue
            value = tile_yield(tile, player, game.scenario.civilizations[owner], rules)
            surrounding = []
            for neighbor in game.world.neighbors(tile):
                known = self.tile(point(neighbor))
                if known is not None:
                    yields = tile_yield(known, player, game.scenario.civilizations[owner], rules)
                    surrounding.append(3 * yields.food + 2 * yields.shields + yields.commerce)
            score = 4 * value.food + 3 * value.shields + 2 * value.commerce + sum(sorted(surrounding)[-3:]) / 3 - cost
            options.append((score, position))
        return [position for _, position in sorted(options, reverse=True)[:3]]


@dataclass
class CampaignProjection:
    request: dict
    sites: dict[Point, int]
    towns: dict[int, int]
    players: dict[int, int]
    units: dict[int, int]
    buildings: dict[int, int]
    technologies: dict[int, int]


def project_campaign(survey: Survey, destinations: Iterable[Point], partners: Iterable[int],
                     priority_cities: Iterable[int], *, include_fortification: bool = False) -> CampaignProjection:
    game, owner = survey.game, survey.owner
    rules = game.scenario.rules
    limit = rules.global_rules[0]
    civ = game.scenario.civilizations[owner]
    player = game.players[owner]
    difficulty = game.scenario.difficulties[game.difficulty]
    wanted = set(priority_cities)
    own = sorted(survey.own, key=lambda city: (city.id not in wanted, not city.capital, city.id))[:20]
    anchor = own[0]
    focus = game.world.tile_at(anchor.x, anchor.y)
    assert focus is not None
    known_contacts = {other for other in player.contacts if other > 0 and not game.players[other].defeated}
    nearby = sorted((city for city in survey.cities if city.owner in known_contacts),
                    key=lambda city: (city.id not in wanted,
                                      distance(game.world, focus, game.world.tile_at(city.x, city.y))))
    contacts = list(dict.fromkeys([*(other for other in partners if other in known_contacts),
                                  *(city.owner for city in nearby), *sorted(known_contacts)]))[:CONTACT_LIMIT]
    players = {other: id for id, other in enumerate([owner, *contacts])}
    towns = {point(city): city for city in [*own, *nearby[:10]] if city.owner in players}
    moving = [unit for unit in game.units if unit.owner == owner and unit.settler_mission is not None
              and unit.settler_mission.destination is not None and unit.settler_mission.escort is not None][:4]
    points = dict.fromkeys([*towns, *destinations, *(unit.settler_mission.destination for unit in moving)])
    start_units = [unit for unit in game.units if unit.owner in players and unit.transported_by is None
                   and unit.hit_points > 0 and rules.units[unit.prototype].domain == UnitDomain.LAND
                   and (unit.owner == owner or point(unit) in survey.knowledge.visible) and survey.land(point(unit)) is not None]
    start_units.sort(key=lambda unit: (point(unit) not in points, unit.owner != owner, unit.id))
    ghosts: dict[Point, int] = {(-other, -1): other for other in contacts if not any(city.owner == other for city in towns.values())}
    for unit in start_units:
        if len(points) < SITE_LIMIT - len(ghosts):
            points.setdefault(point(unit), None)
    routes = survey.routes(point(anchor))
    camps: set[Point] = set()
    for pos in sorted(routes, key=routes.__getitem__):
        tile = survey.land(pos)
        if tile is not None and tile.overlays & Overlay.BARBARIAN_CAMP and len(points) < SITE_LIMIT - len(ghosts):
            points.setdefault(pos, None)
            camps.add(pos)
    points.update(dict.fromkeys(ghosts))
    sites = {pos: i for i, pos in enumerate(points)}
    start_units = [unit for unit in start_units if point(unit) in sites]

    tech_ids = {index: new for new, index in enumerate(i for i, tech in enumerate(rules.technologies) if tech.era >= 0)}
    rate = game.scenario.world_size.tech_rate if game.scenario.world_size is not None else 10
    techs = [{'name': tech.name, 'era': tech.era, 'cost': max(1, round(tech.cost * rate / max(1, difficulty.ai_cost_factor))),
              'prerequisites': [tech_ids[i] for i in tech.prerequisites if i in tech_ids],
              'optional': bool(tech.effects & TechnologyEffect.OPTIONAL_FOR_ERA)}
             for i, tech in enumerate(rules.technologies) if i in tech_ids]
    catalogue, unit_ids = [], {}
    present = {unit.prototype for unit in start_units}
    barb = limit.basic_barbarian_unit_type
    for i, unit in enumerate(rules.units):
        allowed = [players[o] for o in unit.available_to if o in players]
        unit_role = role(unit)
        if unit.domain != UnitDomain.LAND or not (allowed or i in present or i == barb):
            continue
        if unit_role == 'military' and not (unit.attack or unit.defense or i in present):
            continue
        unit_ids[i] = len(catalogue)
        catalogue.append({'name': unit.name, 'role': unit_role, 'shields': max(1, min(100_000, city_unit_cost(game, anchor, unit))),
                          'population': max(0, min(99, unit.population_cost)), 'attack': max(0, min(1000, unit.attack)),
                          'defense': max(0, min(1000, unit.defense)),
                          'movement': 0 if unit.abilities & UnitAbility.IMMOBILE else max(0, min(100, unit.movement)),
                          'support': unit.require_support, 'available_to': allowed,
                          'prerequisite': tech_ids.get(unit.prerequisite),
                          'resources': [r for r in unit.required_resources if 0 <= r < len(rules.resources)],
                          'producible': bool(allowed and unit.shield_cost and not unit.unproducible
                                            and not unit.abilities & (UnitAbility.ARMY | UnitAbility.KING))})
    if not limit.allow_lesser_unit_production:
        for index, mapped in unit_ids.items():
            upgrade = unit_ids.get(rules.units[index].upgrade_to)
            if upgrade is not None and not catalogue[upgrade]['resources']:
                if set(catalogue[upgrade]['available_to']) >= set(catalogue[mapped]['available_to']):
                    catalogue[mapped]['obsolete_with'] = catalogue[upgrade]['prerequisite']
    projected_buildings, building_ids = [], {}
    for i, building in enumerate(rules.buildings):
        if building.is_wealth_placeholder or building.cost <= 0 or building.population_cost:
            continue
        flags = building.effects
        building_ids[i] = len(projected_buildings)
        projected_buildings.append({
            'name': building.name, 'shields': max(1, city_building_cost(game, anchor, building)),
            'upkeep': max(0, building.maintenance_cost), 'prerequisite': tech_ids.get(building.required_advance),
            'resources': [r for r in (building.required_resource1, building.required_resource2) if 0 <= r < len(rules.resources)],
            'food_retention': 50 if flags & BuildingEffect.DOUBLES_CITY_GROWTH_RATE else 0,
            'content_faces': max(0, building.content_faces - building.unhappy_faces),
            'permits_size': 2 if flags & BuildingEffect.ALLOWS_CITY_SIZE3 else int(bool(flags & BuildingEffect.ALLOWS_CITY_SIZE2)),
            'tax_bonus': round(100 * building.commerce_bonus) if building.commerce_bonus is not None else 50 * bool(flags & BuildingEffect.PLUS50_PERCENT_COMMERCE),
            'science_bonus': round(100 * building.research_bonus) if building.research_bonus is not None else 50 * bool(flags & BuildingEffect.PLUS50_PERCENT_RESEARCH),
            'defense_bonus': max(0, building.defense_bonus), 'veteran_units': bool(flags & BuildingEffect.VETERAN_GROUND_UNITS),
        })

    sites_data, cities = [], []
    hydro = Hydrology.from_world(game.world)
    for pos in points:
        town = towns.get(pos)
        ghost = ghosts.get(pos)
        owned = town is not None and town.owner == owner
        tile = None if ghost is not None else survey.tile(pos)
        resident_count = 2 if ghost is not None else min(100, town.size) if town is not None else 0
        target_owner = ghost if ghost is not None else town.owner if town is not None else None
        sites_data.append(project_site(survey, tile, town if owned else None, resident_count, player, civ, hydro,
                                       unit_ids, building_ids))
        cities.append({'owner': players.get(target_owner), 'x': pos[0], 'y': pos[1], 'gold': 0, 'shields': 0,
                       'stock': max(0, min(100_000, town.shields_stored)) if owned else 0, 'troops': 0, 'happiness': 50})

    government = rules.governments[player.government]
    settings, setup = [], []
    foreign_ports = defaultdict(list)
    for pos, town in towns.items():
        foreign_ports[town.owner].append(pos)
    commerce = player_commerce(game, player, hydro=hydro)
    for other in players:
        nation = game.scenario.civilizations[other]
        owned = other == owner
        estimate = max(1, len(foreign_ports[other]))
        temperament = max(0, min(4, nation.aggression))
        settings.append({'name': nation.name, 'gold': player.gold if owned else 25 + 25 * estimate,
                         'aggression': 25 + temperament * 15, 'cooperation': 65 - temperament * 7,
                         'militarism': 75 if 'militaristic' in {trait.casefold() for trait in nation.traits} else 40,
                         'expansionism': 75 if 'expansionist' in {trait.casefold() for trait in nation.traits} else 50,
                         'reputation': game.diplomacy.standing(other),
                         'net_commitments': commerce.from_other_civilizations - commerce.to_other_civilizations if owned else 0})
        setup.append({'free_support': [max(0, free + difficulty.support_per_settlement) for free in
                                      (government.free_units_per_town, government.free_units_per_city,
                                       government.free_units_per_metropolis)] if owned else [1, 2, 4],
                      'unit_upkeep': max(0, government.unit_cost) if owned and government.free_units != -1 else (0 if owned else 2),
                      'military_police': max(0, government.military_police_limit) if owned else 1,
                      'content_citizens': max(0, difficulty.content_citizens), 'opening_bonus': [],
                      'known_technologies': sorted(tech_ids[t] for t in player.known_technologies if t in tech_ids) if owned
                      else [index for index, t in enumerate(techs) if t['era'] < max(0, player.era - 1)]})
    route_matrix, corridors = project_routes(survey, sites, towns, players)
    diplomacy = project_diplomacy(game, owner, players)
    barbarian = unit_ids.get(barb)
    if barbarian is not None and not (catalogue[barbarian]['attack'] and catalogue[barbarian]['movement']):
        barbarian = None
    science = None if player.researching not in tech_ids else {
        'technology': tech_ids[player.researching], 'progress': max(0, player.beakers), 'turns': max(0, player.turns_researched)}
    units = [{'owner': players[unit.owner], 'site': sites[point(unit)], 'kind': unit_ids[unit.prototype]} for unit in start_units]
    unit_locations = {unit.id: index for index, unit in enumerate(start_units)}
    expeditions = [{'settler': unit_locations[settler.id], 'escort': unit_locations[mission.escort],
                    'destination': sites[mission.destination], 'remaining': max(1, len(mission.remaining_steps))}
                   for settler in moving if (mission := settler.settler_mission) is not None
                   and settler.id in unit_locations and mission.escort in unit_locations]
    omitted = sum(requires_unit_support(game, unit) for unit in game.units if unit.owner == owner) - sum(
        catalogue[row['kind']]['support'] for row in units if row['owner'] == 0)
    request = {'scenario': {'version': 2, 'civilizations': settings, 'cities': cities, 'travel': route_matrix,
                            'relations': diplomacy.pop('relations'), 'corridors': corridors,
                            'campaign': {'rules': {'food_per_citizen': limit.food_consumption_per_citizen,
                                                   'food_boxes': list(limit.food_boxes),
                                                   'town_size': limit.maximum_level1_city_size,
                                                   'city_size': limit.maximum_level2_city_size,
                                                   'shields_per_gold': max(1, limit.shields_cost_per_gold),
                                                   'min_research_turns': limit.minimum_research_time,
                                                   'max_research_turns': limit.maximum_research_time,
                                                   'barbarian_unit': barbarian},
                                         'players': setup, 'sites': sites_data, 'unit_types': catalogue,
                                         'buildings': projected_buildings, 'technologies': techs, 'units': units,
                                         'resource_technologies': [tech_ids.get(r.prerequisite) for r in rules.resources],
                                         'camps': [{'site': sites[pos], 'first_spawn': 2 + idx % 5, 'interval': 9}
                                                   for idx, pos in enumerate(sorted(camps))]
                                         if barbarian is not None and game.barbarian_activity > 0 else []}},
               'research': science, 'hit_points': [unit.hit_points for unit in start_units], 'expeditions': expeditions,
               'support_adjustment': difficulty.additional_free_support - omitted, **diplomacy}
    if include_fortification:
        request['fortified'] = [unit.fortified for unit in start_units]
    return CampaignProjection(request, sites, {city.id: sites[pos] for pos, city in towns.items()},
                              players, unit_ids, building_ids, tech_ids)


def project_site(survey, tile, town, population, player, civ, hydro, units, buildings) -> dict:
    game = survey.game
    rules = game.scenario.rules
    if tile is None:
        center = {'food': 2, 'shields': 1, 'commerce': 2}
        work = {'base': {'food': 2, 'shields': 1, 'commerce': 1}, 'improved': {'food': 2, 'shields': 2, 'commerce': 2}, 'work_turns': 5}
        return {'center': center, 'population': population, 'foundable': False, 'tiles': [work] * 4}
    seen = point(tile) in survey.actual
    center_city = town if town is not None else City(-1, player.civilization, '', tile.x, tile.y, False, False, 1, 1, False, None)
    context = dict(freshwater=seen and hydro.fresh_access(game.world, tile), coastal=seen and hydro.coastal(game.world, tile),
                   river=seen and bool(river_edges(game.world, tile)))
    center = output(tile_yield(tile, player, civ, rules, center=center_city, **context))
    work, resources = [], set()
    if tile.resource >= 0:
        resources.add(tile.resource)
    for raw, rank in tiles_with_rank(game.world, tile, rules.workable_rank):
        other = survey.tile(point(raw))
        if rank == 0 or other is None or len(work) >= 24:
            continue
        river = point(other) in survey.actual and bool(river_edges(game.world, other))
        base = output(tile_yield(other, player, civ, rules, river=river))
        terrain = rules.terrains[other.overlay_terrain]
        task = Overlay.IRRIGATION if base['food'] < 2 and terrain.improvements.irrigation is not None else Overlay.MINE
        after = replace(other, overlays=(other.overlays & ~(Overlay.MINE | Overlay.IRRIGATION)) | task | Overlay.ROAD)
        improved = output(tile_yield(after, player, civ, rules, river=river)) if not is_water(other) else base
        work.append({'base': base, 'improved': {key: max(value, improved[key]) for key, value in base.items()},
                     'work_turns': max(1, terrain.movement_cost + 3)})
        if other.resource >= 0:
            resources.add(other.resource)
    order = {'kind': 'idle'}
    if town is not None:
        if town.producing_unit in units:
            order = {'kind': 'unit', 'id': units[town.producing_unit]}
        elif town.producing_building in buildings:
            order = {'kind': 'building', 'id': buildings[town.producing_building]}
        elif town.producing_inflow is Inflow.WEALTH:
            order = {'kind': 'wealth'}
    return {'center': center, 'capital': bool(town is not None and town.capital), 'capital_commerce': center['commerce'],
            'tiles': work, 'resources': sorted(resources), 'foundable': survey.land(point(tile)) is not None
            and rules.terrains[tile.overlay_terrain].allow_cities,
            'fresh_water': context['freshwater'], 'defense_bonus': max(0, rules.terrains[tile.overlay_terrain].defense_bonus),
            'population': population, 'food_stored': 0 if town is None else max(0, min(10_000, town.food_stored)), 'order': order,
            'buildings': [] if town is None else [buildings[item.building] for item in town.buildings if item.building in buildings]}


def project_routes(survey, sites, towns, players) -> tuple[list, list]:
    points = list(sites)
    settlements = [(pos, city.owner) for pos, city in towns.items()]
    foreign = frozenset(players) - {survey.owner}
    blocked = foreign - survey.game.diplomacy.passage_grants(survey.owner, survey.game.turn)
    base = [[None] * len(sites) for _ in sites]
    for i, start in enumerate(points):
        routes = survey.routes(start)
        base[i][i] = 0
        for j in range(i + 1, len(points)):
            cost = routes.get(points[j])
            if cost is not None:
                base[i][j] = base[j][i] = cost
    corridors = []
    hosts = {owner: pos for pos, owner in settlements if owner in foreign}
    for start, owner in settlements:
        if owner != survey.owner:
            continue
        for end, target in settlements:
            if target == owner:
                continue
            direct = survey.routes(start, blocked - {target})
            i, j = sites[start], sites[end]
            base[i][j] = base[j][i] = direct.get(end)
            for host, through in hosts.items():
                if host == target:
                    continue
                shortcut = survey.routes(start, blocked - {host, target}).get(end)
                if shortcut is not None and shortcut < (direct.get(end) or survey.route_limit + 1):
                    corridors.append({'from': i, 'to': j, 'through': sites[through], 'cost': shortcut})
    return base, corridors


def project_diplomacy(game, owner, players) -> dict:
    relations, truce, locked, war_locked = [], [], [], []
    diplomacy = game.diplomacy

    def remaining(a, b, kinds) -> int:
        relation = diplomacy.relationships.get((a, b))
        return max((deal.turns_remaining(game.turn) for deal in relation.deals
                    if deal.kind in kinds and deal.duration > 0 and deal.is_active(game.turn)), default=0) if relation else 0

    def access(traveler, host) -> int:
        if not diplomacy.has_passage(traveler, host, game.turn):
            return 0
        relation = diplomacy.relationships[traveler, host]
        return max((deal.turns_remaining(game.turn) for deal in relation.deals
                    if grants_passage(deal) and deal.duration > 0 and deal.is_active(game.turn)), default=72)

    for a, b in combinations(players, 2):
        # Only the actor's treaties and mutual defense guarantees are observed.
        war = a == owner and diplomacy.at_war(a, b)
        contact = a == owner or diplomacy.relationships.get((a, b)) is not None and diplomacy.relationships[a, b].mutual_protection
        defense = max(remaining(a, b, (DealKind.MUTUAL_PROTECTION, DealKind.DEFENSIVE_PACT)),
                      remaining(b, a, (DealKind.MUTUAL_PROTECTION, DealKind.DEFENSIVE_PACT))) if contact and not war else 0
        signed_defense = max(remaining(a, b, (DealKind.DEFENSIVE_PACT,)),
                             remaining(b, a, (DealKind.DEFENSIVE_PACT,))) > 0
        if contact and not war and defense == 0 and diplomacy.relationships.get((a, b)) is not None:
            relation = diplomacy.relationships[a, b]
            if relation.mutual_protection and not any(deal.kind == DealKind.DEFENSIVE_PACT for deal in relation.deals):
                defense = 72
        ab, ba = players[a], players[b]
        memory = diplomacy.war_memories.get((min(a, b), max(a, b))) if war else None
        relations.append({'a': ab, 'b': ba, 'contact': contact, 'trust': -25 if war else 8,
                          'war_turns': max(1, game.turn - memory.started) if memory is not None else int(war),
                          'defense_turns': defense,
                          'non_aggression_turns': remaining(a, b, (DealKind.NON_AGGRESSION,)) if a == owner and not war else 0,
                          'a_passage_turns': access(a, b) if a == owner else 0,
                          'b_passage_turns': access(b, a) if a == owner else 0,
                          'context': {'exact_timers': True, 'defense_honor_bonus': signed_defense}})
        if a == owner:
            peace = remaining(a, b, (DealKind.PEACE,))
            if peace:
                truce.append((ab, ba, peace))
            if diplomacy.locked_peace(a, b):
                locked.append((ab, ba))
            if diplomacy.locked_war(a, b):
                war_locked.append((ab, ba))
    debts = [{'borrower': players[loan.borrower], 'lender': players[loan.lender], 'remaining': loan.remaining,
              'installments': loan.installments} for loan in diplomacy.loans if owner in (loan.borrower, loan.lender)
             and loan.borrower in players and loan.lender in players]
    return {'relations': relations, 'debts': debts, 'truce': truce, 'peace_locked': locked, 'war_locked': war_locked}
