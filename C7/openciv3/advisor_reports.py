"""Immutable advisor snapshots over the typed engine; no UI or script runtime."""
from collections import Counter
from dataclasses import dataclass
from .building_effects import culture_rates, spaceship_parts_built, spaceship_requirements
from .building_rules import BuildingEffect
from .game_state import GameState
from .player_economy import UnitSupport, unit_support
from .rules import ResourceKind
from .trade_network import TradeNetwork


def world_report(game: GameState, owner: int, view: str) -> tuple[str, ...]:
    """Build current report rows while respecting the player's map visibility."""
    rules = game.scenario.rules
    own_cities = [city for city in game.cities if city.owner == owner]
    visible = game.visibility[owner].visible
    observed = [city for city in game.cities if city.owner == owner or (city.x, city.y) in visible]
    if view == 'WondersView':
        locations = {entry.building: city.name for city in observed for entry in city.buildings}
        completed = game.great_wonders_built | locations.keys()
        return tuple(f'{building.name} · {locations.get(index, "Location undisclosed")}'
                     for index, building in enumerate(rules.buildings)
                     if index in completed and building.effects & BuildingEffect.WONDER) or ('No great wonders completed.',)
    if view == 'SpaceRaceView':
        names = {building.spaceship_part: building.name for building in rules.buildings if building.spaceship_part >= 0}
        owned = spaceship_parts_built(rules, own_cities)
        rows = tuple(f'{names[index]} · {owned[index]} / {count}'
                     for index, count in sorted(spaceship_requirements(rules).items()) if index in names)
        return rows or ('No spaceship components available in this scenario.',)
    raise ValueError(f'Unknown world report: {view}')


def demographics_report(game: GameState, owner: int) -> tuple[tuple[str, ...], tuple[str, ...]]:
    own_cities = [city for city in game.cities if city.owner == owner]
    visible = game.visibility[owner].visible
    observed = (city for city in game.cities if city.owner == owner or (city.x, city.y) in visible)
    ranked = sorted(observed, key=lambda city: (-city.size, -sum(city.culture.values()), city.id))[:5]
    cities = tuple(f'{city.name} · {city.size} residents' for city in ranked)
    return (('Largest visible cities', *(cities or ('No cities visible.',))),
            ('Your civilization', f'Cities · {len(own_cities)}',
             f'Residents · {sum(city.size for city in own_cities)}',
             f'Culture · {sum(city.culture.get(owner, 0) for city in own_cities)}',
             f'Treasury · {game.players[owner].gold} gold',
             f'Units · {sum(unit.owner == owner for unit in game.units)}'))


@dataclass(frozen=True)
class CultureRow:
    city: int
    name: str
    culture: int
    per_turn: int


@dataclass(frozen=True)
class MilitaryRow:
    prototype: int
    name: str
    count: int


@dataclass(frozen=True)
class MilitaryReport:
    units: tuple[MilitaryRow, ...]
    support: UnitSupport


@dataclass(frozen=True)
class ResourceRow:
    resource: int
    name: str
    luxury: bool
    controlled: int
    connected: int


@dataclass(frozen=True)
class ForeignRow:
    civilization: int
    name: str
    leader: str
    at_war: bool
    right_of_passage: bool
    mutual_protection: bool


def culture_report(game: GameState, owner: int) -> tuple[CultureRow, ...]:
    rates = culture_rates(game.cities, game.players, game.world, game.scenario.rules, game.year)
    rows = [CultureRow(city.id, city.name, city.culture.get(owner, 0), rates[city.id])
            for city in game.cities if city.owner == owner]
    return tuple(sorted(rows, key=lambda row: -row.culture))


def military_report(game: GameState, owner: int) -> MilitaryReport:
    counts = Counter(unit.prototype for unit in game.units if unit.owner == owner)
    rows = [MilitaryRow(index, game.scenario.rules.units[index].name, count)
            for index, count in counts.items()]
    return MilitaryReport(tuple(sorted(rows, key=lambda row: row.name)), unit_support(game, game.players[owner]))


def resource_report(game: GameState, owner: int) -> tuple[ResourceRow, ...]:
    player = game.players[owner]
    capital = next((city for city in game.cities if city.owner == owner and city.capital), None)
    connected = TradeNetwork(game, owner=owner).resources_available(capital) if capital is not None else {}
    city_ids = {city.id for city in game.cities if city.owner == owner}
    colonies = game.scenario.colony_owners(game.world)
    controlled = Counter(tile.resource for tile in game.world.tiles
                         if tile.resource >= 0 and (game.ownership.get((tile.x, tile.y)) in city_ids
                           or ((tile.x, tile.y) not in game.ownership and colonies.get((tile.x, tile.y)) == owner)))
    return tuple(ResourceRow(index, resource.name, resource.kind == ResourceKind.LUXURY,
                             controlled[index], connected.get(index, 0))
                 for index, resource in enumerate(game.scenario.rules.resources)
                 if resource.kind != ResourceKind.BONUS
                 and (resource.prerequisite < 0 or resource.prerequisite in player.known_technologies))


def foreign_report(game: GameState, owner: int) -> tuple[ForeignRow, ...]:
    contacts = game.players[owner].contacts
    rows: list[ForeignRow] = []
    for other in game.players:
        rival = other.civilization
        if rival == owner or rival not in contacts or not other.included or other.barbarian or other.defeated:
            continue
        civilization = game.scenario.civilizations[rival]
        relation = game.diplomacy.relationships.get((owner, rival))
        at_war = game.diplomacy.at_war(owner, rival)
        rows.append(ForeignRow(rival, civilization.name, civilization.leader, at_war,
                               not at_war and relation is not None and relation.right_of_passage,
                               not at_war and relation is not None and relation.mutual_protection))
    return tuple(rows)


@dataclass(frozen=True)
class ForeignDealRow:
    civilization: int
    nation: str
    direction: str
    item: str
    status: str = ''


def foreign_deals_report(game: GameState, owner: int) -> tuple[ForeignDealRow, ...]:
    from .recurring_deals import DealKind
    rows: list[ForeignDealRow] = []
    network: TradeNetwork | None = None
    for other in foreign_report(game, owner):
        relationship = game.diplomacy.relationships.get((owner, other.civilization))
        if relationship is None:
            continue
        for deal in relationship.deals:
            status = ''
            if deal.kind == DealKind.GOLD_PER_TURN:
                item = f'{deal.gold} gold per turn'
            elif deal.kind in (DealKind.RESOURCE_PER_TURN, DealKind.LUXURY_PER_TURN):
                item = deal.resource
                if network is None:
                    network = TradeNetwork(game, owner=owner)
                status = network.delivery_status(owner, other.civilization, deal)
            else:
                continue
            rows.append(ForeignDealRow(other.civilization, other.name, deal.direction.value, item, status))
    return tuple(rows)
