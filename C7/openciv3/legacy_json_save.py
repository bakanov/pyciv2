"""Decode the rules and map of an OpenCiv3 save from the .NET engine."""
from dataclasses import dataclass, replace
from codecs import lookup
import json
from math import isfinite
from pathlib import Path
from typing import cast
from zipfile import ZipFile, is_zipfile

from .binary import Record
from .borders import calculate_ownership, expansion_level
from .cities import City, CityBuilding, Resident, built_great_wonders
from .building_effects import culture_rates
from .citizen_allocation import allocate_citizens
from .citizen_moods import recalculate_all_moods
from .diplomacy import Relationship, initialize_diplomacy
from .game_state import GameState
from .history import HistoryRecord
from .inflows import Inflow
from .json_rules import (
    TERRAIN_KEYS, boolean, decode_standalone_scenario, identifiers, integer,
    object_field, records, reference, strings, text,
)
from .media import Json, MediaCatalog, case_insensitive_file, read_object
from .pedia import PediaIcons
from .players import Player
from .recurring_deals import DealDirection, DealKind, DealType, RecurringDeal
from .savegame import MAX_SAVE_BYTES
from .victory import VictoryResult
from .visibility import TileKnowledge, update_visibility
from .scenario import Scenario
from .scenario_model import CITY_ELIMINATION, VICTORY_POINT_SCORING, WONDER_VICTORY
from .scenario_model import DEFAULT_ERA_IDENTIFIERS as ERAS, ScenarioDefinition
from .standalone import load_ruleset
from .unit_rules import UnitOrder
from .units import Unit, UnitFacing
from .world import OVERLAY_KEYS, Overlay, OwnerKind, StartingLocation, Tile, WorldMap
from .world_textures import assign_textures

Point = tuple[int, int]

_UNIT_HEADINGS: dict[str, UnitFacing] = {
    'north': 'N', 'northeast': 'NE', 'east': 'E', 'southeast': 'SE',
    'south': 'S', 'southwest': 'SW', 'west': 'W', 'northwest': 'NW',
}

_RIVERS = ('North', 'Northeast', 'East', 'Southeast', 'South', 'Southwest', 'West', 'Northwest')



@dataclass(frozen=True)
class LegacyWorld:
    definition: ScenarioDefinition
    tile_positions: dict[str, Point]
    cleared_forests: frozenset[Point]


def _decode_overlays(keys: tuple[str, ...]) -> Overlay:
    flags = Overlay(0)
    for key in keys:
        if key == 'ruins':
            continue
        if key not in OVERLAY_KEYS:
            raise ValueError(f'Unknown legacy tile overlay {key!r}')
        flags |= OVERLAY_KEYS[key]
    return flags


def _restore_stock_aircraft(root: dict[str, Json]) -> dict[str, Json]:
    """Fill legacy omissions for the stock aircraft roster with matching stats."""
    if text(root, 'scenarioSearchPath'):
        return root
    rows = records(root, 'unitPrototypes')
    aircraft = [row for row in rows if any(category.casefold() == 'air' for category in strings(row, 'categories'))]
    if not aircraft or all('operationalRange' in row for row in aircraft):
        return root
    stock = load_ruleset(Path(__file__).resolve().parents[1])
    stock_aircraft = {text(row, 'name'): row for row in records(stock, 'unitPrototypes')
                      if 'Air' in strings(row, 'categories')}

    def fingerprint(row: dict[str, Json]) -> tuple[int, ...]:
        fields = ('shieldCost', 'populationCost', 'hpBonus', 'movement', 'attack', 'defense',
                  'bombard', 'bombardRange', 'rateOfFire', 'capacity')
        return tuple(integer(row, field) for field in fields)

    if ({text(row, 'name') for row in aircraft} != stock_aircraft.keys()
            or any(fingerprint(row) != fingerprint(stock_aircraft[text(row, 'name')]) for row in aircraft)):
        return root
    revised: list[Json] = []
    for row in rows:
        original = stock_aircraft.get(text(row, 'name'))
        if original is not None and 'operationalRange' not in row:
            actions = strings(row, 'actions')
            restored = [order for order in strings(original, 'actions')
                        if order in ('bombing', 'rebase') and order not in actions]
            row = {**row, 'operationalRange': integer(original, 'operationalRange'),
                   'actions': [*actions, *restored]}
        revised.append(row)
    return {**root, 'unitPrototypes': revised}


def decode_legacy_world(root: dict[str, Json], source: Path) -> LegacyWorld:
    """Read the saved map and retain tile IDs for references in the save."""
    data = object_field(root, 'map')
    width, height = integer(data, 'tilesWide'), integer(data, 'tilesTall')
    if 'worldSizes' not in root:
        selected = object_field(object_field(root, 'worldCharacteristics'), 'worldSize')
        root = {**root, 'worldSizes': [{**selected, 'width': width, 'height': height}]}
    definition, sizes = decode_standalone_scenario(_restore_stock_aircraft(root), source)
    search_path = text(root, 'scenarioSearchPath')
    if search_path:
        definition.options = replace(definition.options, mod_paths=tuple(
            entry.strip() for entry in search_path.split(';') if entry.strip()
        ))
    rows = records(data, 'tiles')
    if width <= 0 or width % 2 or height <= 0 or len(rows) != width // 2 * height:
        raise ValueError('Legacy map tile count does not match its staggered grid')

    positions: dict[str, Point] = {}
    tiles: dict[Point, Tile] = {}
    cleared: set[Point] = set()
    textures: dict[Point, tuple[int, int]] = {}
    terrains = {key: index for index, key in enumerate(TERRAIN_KEYS)}
    resources = identifiers(records(root, 'resources'), 'key')
    for row in rows:
        x, y = integer(row, 'x', -1), integer(row, 'y', -1)
        point = (x, y)
        if not (0 <= x < width and 0 <= y < height and x % 2 == y % 2) or point in tiles:
            raise ValueError(f'Invalid or duplicate legacy tile position {point}')
        tile_id = text(row, 'id')
        if not tile_id or tile_id in positions:
            raise ValueError(f'Missing or duplicate legacy tile ID {tile_id!r}')
        positions[tile_id] = point
        features, overlay_keys = set(strings(row, 'features')), strings(row, 'overlays')
        if 'hasHadForestCleared' in features:
            cleared.add(point)
        rivers = sum(1 << index for index, name in enumerate(_RIVERS) if 'river' + name in features)
        bonuses = sum(bit for name, bit in (('bonusShield', 1), ('snowCapped', 16), ('pineForest', 32))
                      if name in features)
        overlays = _decode_overlays(overlay_keys)
        base = reference(row, 'baseTerrain', terrains)
        if base < 0:
            raise ValueError(f'Legacy tile {tile_id} has no base terrain')
        overlay = reference(row, 'overlayTerrain', terrains)
        extra = object_field(row, 'extraInfo') if row.get('extraInfo') is not None else {}
        if extra:
            textures[point] = integer(extra, 'baseTerrainFileID'), integer(extra, 'baseTerrainImageID')
        tiles[point] = Tile(x, y, reference(row, 'resource', resources), 0, 0, base,
                            base if overlay < 0 else overlay, integer(row, 'continent'), rivers, overlays,
                            bonuses, 0, -1, -1, -1, False, int('ruins' in overlay_keys), 0,
                            freshwater=boolean(row, 'isFreshWater') if 'isFreshWater' in row else None)

    start_rows = records(data, 'startingLocations') if 'startingLocations' in data else ()
    starts = tuple(StartingLocation(OwnerKind.NONE, -1, *positions[text(row, 'id')]) for row in start_rows)
    size = next((item for item in sizes if (item.width, item.height) == (width, height)), None)
    seed = integer(root, 'seed')
    world = WorldMap(width, height, boolean(data, 'wrapHorizontally'), boolean(data, 'wrapVertically'),
                     False, seed, size.civilization_count if size else len(starts),
                     size.civilization_distance if size else 0, (),
                     tuple(tiles[x, y] for y in range(height) for x in range(y % 2, width, 2)),
                     (), (), starts)
    if len(textures) < len(tiles):
        world = assign_textures(world)
    world = replace(world, tiles=tuple(
        replace(tile, texture_file=texture[0], texture_index=texture[1])
        if (texture := textures.get((tile.x, tile.y))) is not None else tile
        for tile in world.tiles
    ))
    definition.world = world
    definition.seed = seed
    if size is not None:
        definition.world_size = replace(size, tech_rate=integer(data, 'techRate', size.tech_rate),
                                        optimal_cities=integer(data, 'optimalNumberOfCities', size.optimal_cities))
    return LegacyWorld(definition, positions, frozenset(cleared))


def player_civilizations(root: dict[str, Json], definition: ScenarioDefinition) -> dict[str, int]:
    """Resolve the legacy player IDs to the Python engine's civilization indices."""
    civilizations = {civ.name: civ.index for civ in definition.civilizations}
    rows = records(root, 'players')
    result = {key: reference(rows[index], 'civilization', civilizations)
              for key, index in identifiers(rows, 'id').items()}
    if -1 in result.values() or len(set(result.values())) != len(result):
        raise ValueError('Missing or duplicate civilization among legacy players')
    return result


def _number(row: dict[str, Json], key: str) -> float:
    value = row.get(key, 0)
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not isfinite(value) or value < 0:
        raise ValueError(f'{key} must be a finite nonnegative number')
    return float(value)


def _position(row: dict[str, Json]) -> Point:
    return integer(row, 'x', -1), integer(row, 'y', -1)


def decode_legacy_units(root: dict[str, Json], definition: ScenarioDefinition) -> list[Unit]:
    world = definition.world
    if world is None:
        raise ValueError('Legacy units require a decoded map')
    owners = player_civilizations(root, definition)
    nationalities = {civ.name: civ.index for civ in definition.civilizations}
    prototypes = identifiers(records(root, 'unitPrototypes'), 'name')
    experience = identifiers(records(root, 'experienceLevels'), 'key')
    jobs = identifiers(records(root, 'terraForms'), 'id')
    rows = records(root, 'units')
    unit_ids = identifiers(rows, 'id')
    units: list[Unit] = []
    for index, row in enumerate(rows):
        owner = reference(row, 'owner', owners)
        prototype = reference(row, 'prototype', prototypes)
        rank = reference(row, 'experience', experience)
        name = text(row, 'id')
        point = _position(object_field(row, 'currentLocation'))
        if min(owner, prototype, rank) < 0 or world.tile_at(*point) is None:
            raise ValueError(f'Legacy unit {name} has incomplete placement or rules')
        previous = _position(object_field(row, 'previousLocation'))
        if previous == (-1, -1):
            previous = point
        elif world.tile_at(*previous) is None:
            raise ValueError(f'Legacy unit {name} has an invalid previous location')
        nationality = nationalities.get(text(row, 'nationality'), owner)
        transport = reference(row, 'loadedOnUnitId', unit_ids)
        if transport == index:
            raise ValueError(f'Legacy unit {name} is its own transport')
        job = reference(row, 'workerJob', jobs)
        action = ''
        if boolean(row, 'isAutomated'):
            orders = definition.rules.units[prototype].orders
            action = 'automate' if orders & UnitOrder.AUTOMATE else 'explore'
        path = records(row, 'path') if row.get('path') is not None else ()
        destination = _position(path[-1]) if path else None
        if destination is not None and world.tile_at(*destination) is None:
            raise ValueError(f'Legacy unit {name} has an invalid route destination')
        units.append(Unit(index, prototype, owner, nationality, text(row, 'name') or definition.rules.units[prototype].name,
                          *point, *previous, rank, integer(row, 'hitPointsRemaining'),
                          _number(row, 'movePointsRemaining'), action=action,
                          transported_by=None if transport < 0 else transport,
                          worker_job=None if job < 0 else job, worker_progress=_number(row, 'workerProgressTowardsJob'),
                          fortified=text(row, 'action') == 'fortified',
                          skipped_with_full_movement=boolean(row, 'skippedWithFullMovement'),
                          goto_destination=destination,
                          facing_override=_UNIT_HEADINGS.get(text(row, 'facingDirection').casefold())))
    return units


def decode_legacy_players(root: dict[str, Json], definition: ScenarioDefinition) -> list[Player]:
    """Restore player finance, research, and turn flags in civilization order."""
    owners = player_civilizations(root, definition)
    governments = identifiers(records(root, 'governments'), 'id')
    technologies = identifiers(records(root, 'techs'), 'id')
    default_government = next((i for i, rule in enumerate(definition.rules.governments) if rule.default_type), 0)
    players = [Player(civ.index, False, False, False, default_government, 0, 0,
                      civ.primary_color, civ.secondary_color) for civ in definition.civilizations]
    for row in records(root, 'players'):
        owner = owners[text(row, 'id')]
        player = players[owner]
        government = reference(row, 'governmentId', governments)
        era = text(row, 'eraCivilopediaName', ERAS[0])
        if era not in ERAS:
            raise ValueError(f'Unknown legacy player era {era!r}')
        player.government = default_government if government < 0 else government
        player.era = ERAS.index(era)
        player.included = boolean(row, 'isIncludedInGame', True)
        player.human = boolean(row, 'human')
        player.can_be_picked = boolean(row, 'canBePicked', True)
        player.defeated = boolean(row, 'defeated')
        player.skip_first_turn = boolean(row, 'skipFirstTurn')
        player.has_played_current_turn = boolean(row, 'hasPlayedCurrentTurn')
        player.primary_color = integer(row, 'primaryColorIndex', player.primary_color)
        player.secondary_color = integer(row, 'secondaryColorIndex', player.secondary_color)
        player.gold = integer(row, 'gold')
        player.science_rate = integer(row, 'scienceRate', player.science_rate)
        player.tax_rate = integer(row, 'taxRate', player.tax_rate)
        player.luxury_rate = integer(row, 'luxuryRate')
        player.beakers = integer(row, 'beakers')
        player.turns_researched = integer(row, 'turnsResearched')
        player.free_technologies = integer(row, 'freeTechsRemaining')
        player.anarchy_until = integer(row, 'inAnarchyUntilTurn')
        player.turns_until_priority_reevaluation = integer(row, 'turnsUntilPriorityReevaluation')
        researching = reference(row, 'currentlyResearchedTech', technologies)
        player.researching = researching if researching >= 0 else None
        player.research_queue = [reference({'id': key}, 'id', technologies) for key in strings(row, 'researchQueue')]
        player.known_technologies = set(definition.civilizations[owner].starting_techs)
        player.known_technologies.update(reference({'id': key}, 'id', technologies)
                                         for key in strings(row, 'knownTechs'))
    return players


def decode_legacy_cities(root: dict[str, Json], definition: ScenarioDefinition) -> list[City]:
    """Convert saved city production, population, buildings, and culture."""
    world = definition.world
    if world is None:
        raise ValueError('Legacy cities require a decoded map')
    if 'cities' not in root:
        return []
    owners = player_civilizations(root, definition)
    civilizations = {civ.name: civ.index for civ in definition.civilizations}
    buildings = identifiers(records(root, 'buildings'), 'name')
    prototypes = identifiers(records(root, 'unitPrototypes'), 'name')
    citizen_types = identifiers(records(root, 'citizenTypes'), 'id')
    default_citizen = next((i for i, rule in enumerate(definition.rules.citizens) if rule.default_citizen), 0)
    rules = definition.rules.global_rules[0]
    rows = records(root, 'cities')
    identifiers(rows, 'id')
    cities: list[City] = []
    centers: set[Point] = set()
    for index, row in enumerate(rows):
        owner = reference(row, 'owner', owners)
        point = _position(object_field(row, 'location'))
        city_id = text(row, 'id')
        if owner < 0 or world.tile_at(*point) is None or point in centers:
            raise ValueError(f'Invalid owner or location for legacy city {city_id}')
        centers.add(point)
        city = City(index, owner, text(row, 'name'), *point, boolean(row, 'capital'), False, 1, 1, False, None,
                    food_stored=integer(row, 'foodStored'), shields_stored=integer(row, 'shieldsStored'),
                    pop_rush_unhappiness_turns=integer(row, 'turnsOfUnhappinessDueToPopRushing'))
        for key, value in object_field(row, 'perPlayerCulture').items():
            player = reference({'id': key}, 'id', owners)
            city.culture[player] = integer({'culture': value}, 'culture')
        city.border_level = expansion_level(city)
        production = text(row, 'producible')
        if production:
            kind = text(row, 'producibleType')
            if kind == 'unit':
                city.select_unit(reference(row, 'producible', prototypes))
            elif kind == 'building':
                city.select_building(reference(row, 'producible', buildings))
            elif kind == 'inflow':
                city.select_inflow(Inflow.from_legacy_name(production))
            else:
                raise ValueError(f'Unknown legacy production type {kind!r}')
        for item in records(row, 'buildings') if 'buildings' in row else ():
            building = reference(item, 'building', buildings)
            builder = reference(item, 'builtByPlayer', owners)
            if building < 0:
                raise ValueError(f'Missing building in legacy city {city_id}')
            city.buildings.append(CityBuilding(building, owner if builder < 0 else builder,
                                               integer(item, 'year'), integer(item, 'totalCulture')))
        for resident in records(row, 'residents') if 'residents' in row else ():
            citizen = reference(resident, 'citizenType', citizen_types)
            nationality = civilizations.get(text(resident, 'nationality'), owner)
            raw_tile = resident.get('tileWorked')
            worked = _position(object_field(resident, 'tileWorked')) if raw_tile is not None else (-1, -1)
            if worked != (-1, -1) and world.tile_at(*worked) is None:
                raise ValueError(f'Invalid worked tile in legacy city {city_id}')
            city.residents.append(Resident(default_citizen if citizen < 0 else citizen, nationality, index,
                                           None if worked == (-1, -1) else worked))
        if not city.residents:
            city.residents.extend(Resident(default_citizen, owner, index) for _ in range(integer(row, 'size')))
        city.level = 1 + int(city.size > rules.maximum_level1_city_size) + int(city.size > rules.maximum_level2_city_size)
        cities.append(city)
    return cities


_DEAL_KINDS = dict(zip(
    ('peace', 'mutualProtectionPact', 'rightOfPassage', 'militaryAlliance', 'tradeEmbargo',
     'goldPerTurn', 'resourcePerTurn', 'luxuryPerTurn'), DealKind, strict=True,
))


def decode_legacy_game(root: dict[str, Json], source: Path, *, encoding: str = 'cp1252') -> GameState:
    """Rebuild the saved world and validate it before handing it to the turn engine."""
    saved = decode_legacy_world(root, source)
    scenario = saved.definition
    # The save is Unicode; its companion scenario art catalogs can still use
    # the configured Civilization III code page.
    lookup(encoding)
    metadata = replace(scenario.scenario, encoding=encoding)
    scenario.scenario = metadata
    scenario.defaults = metadata
    world = scenario.world
    assert world is not None
    players = decode_legacy_players(root, scenario)
    humans = [player.civilization for player in players if player.human and player.included]
    if len(humans) != 1:
        raise ValueError('Legacy save requires exactly one included human player')
    human = humans[0]
    units = decode_legacy_units(root, scenario)
    cities = decode_legacy_cities(root, scenario)
    turn = integer(root, 'turnNumber')
    year = scenario.options.calendar.date(turn).year
    conditions = object_field(root, 'victoryConditions')
    victory_flags = sum(1 << i for i, key in enumerate((
        'allowDominationVictory', 'allowSpaceRaceVictory', 'allowDiplomaticVictory',
        'allowConquestVictory', 'allowCulturalVictory',
    )) if boolean(conditions, key))
    for key, flag in (('allowWonderVictory', WONDER_VICTORY), ('cityElimination', CITY_ELIMINATION),
                      ('victoryLocations', VICTORY_POINT_SCORING)):
        if boolean(conditions, key):
            victory_flags |= flag
    scenario.options = replace(scenario.options, victory_flags=victory_flags)
    difficulty = reference(object_field(root, 'gameDifficulty'), 'id',
                           identifiers(records(root, 'difficulties'), 'id'))
    if difficulty < 0:
        raise ValueError('Legacy save has no game difficulty')
    scenario.selected_civilization = scenario.civilizations[human].name
    scenario.selected_difficulty = scenario.difficulties[difficulty].name
    rates = culture_rates(cities, players, world, scenario.rules, year)
    ownership = calculate_ownership(world, cities, 13, rates)
    # Retain valid assignments when ownership and population rules agree.
    city_owners = {city.id: city.owner for city in cities}
    occupied = {(city.x, city.y) for city in cities}
    for city in cities:
        for resident in city.residents:
            point = resident.tile_worked
            if point is None:
                continue
            if point in occupied or city_owners.get(ownership.get(point, -1)) != city.owner:
                resident.tile_worked = None
            else:
                occupied.add(point)
    allocate_citizens(scenario, cities, players, ownership)
    visibility = {player.civilization: TileKnowledge() for player in players}
    owners = player_civilizations(root, scenario)
    history = {
        reference({'id': key}, 'id', owners): [
            HistoryRecord(integer(entry, 'date'), integer(entry, 'power'), integer(entry, 'score'),
                          integer(entry, 'culture'), integer(entry, 'vp'))
            for entry in records({'history': value}, 'history')
        ] for key, value in object_field(root, 'history').items()
    }
    player_rows = records(root, 'players')
    alliances = records(root, 'alliances') if 'alliances' in root else ()
    if alliances:
        indexed = {integer(row, 'index'): text(row, 'name') for row in alliances}
        named_count = sum(bool(name) for name in indexed.values())
        by_name = {name: index for index, name in indexed.items() if name}
        if len(indexed) != len(alliances) or len(by_name) != named_count or any(
            not 1 <= index <= 4 for index in indexed
        ):
            raise ValueError('Invalid legacy alliance definitions')
        membership = {owners[text(row, 'id')]: reference(row, 'alliance', by_name) for row in player_rows}
        wars: set[tuple[int, int]] = set()
        for left, right in object_field(root, 'allianceWars').items():
            first = reference({'alliance': left}, 'alliance', by_name)
            second = reference({'alliance': right}, 'alliance', by_name)
            if second < 0 or first == second:
                raise ValueError('Invalid legacy locked war')
            wars.add((min(first, second), max(first, second)))
        scenario.options = replace(
            scenario.options, alliance_names=tuple(indexed.get(index, '') for index in range(5)),
            alliance_ids=tuple(max(0, membership.get(owner, 0)) for owner in scenario.options.allowed_civilizations),
            alliance_wars=frozenset(wars),
        )
    diplomacy = initialize_diplomacy(scenario.options, players)
    deal_types = {item.value.replace('_agreement', 'Agreement'): item for item in DealType}
    resource_names = {text(row, 'key'): text(row, 'name') for row in records(root, 'resources')}
    for row in player_rows:
        owner = owners[text(row, 'id')]
        knowledge = visibility[owner]
        known = records(row, 'tileKnowledge') if 'tileKnowledge' in row else ()
        knowledge.reveal(world, {_position(item) for item in known})
        # The legacy serializer omits empty improvement lists. Initialize every
        # explored tile as empty before applying the saved last-seen snapshot.
        knowledge.known_overlays = dict.fromkeys(knowledge.known, Overlay(0))
        knowledge.known_ruins.clear()
        for tile_id, raw_overlays in object_field(row, 'knownTerrainImprovements').items():
            point = saved.tile_positions.get(tile_id)
            if point is None:
                raise ValueError(f'Unknown legacy tile ID in map knowledge: {tile_id}')
            if point in knowledge.known:
                keys = strings({'overlays': raw_overlays}, 'overlays')
                knowledge.known_overlays[point] = _decode_overlays(keys)
                if 'ruins' in keys:
                    knowledge.known_ruins.add(point)
        for key, raw in object_field(row, 'playerRelationships').items():
            rival = reference({'id': key}, 'id', owners)
            if not isinstance(raw, dict):
                raise ValueError('Legacy relationship must be an object')
            players[owner].contacts.add(rival)
            agreements = records(raw, 'multiTurnDeals') if 'multiTurnDeals' in raw else ()
            deals: list[RecurringDeal] = []
            for item in agreements:
                target = reference(item, 'againstPlayer', owners)
                resource = text(item, 'resourcePerTurn')
                deals.append(RecurringDeal(
                    deal_types[text(item, 'dealType')], _DEAL_KINDS[text(item, 'dealSubType')],
                    DealDirection(text(item, 'dealDetails').capitalize()),
                    integer(item, 'goldPerTurn'), resource_names.get(resource, resource),
                    integer(item, 'dealDuration'), integer(item, 'turnStartDeal'),
                    None if target < 0 else target,
                ))
            kinds = {deal.kind for deal in deals}
            diplomacy.relationships[owner, rival] = Relationship(
                diplomacy.locked_war(owner, rival) or (not agreements and not diplomacy.locked_peace(owner, rival)),
                DealKind.MUTUAL_PROTECTION in kinds or diplomacy.locked_peace(owner, rival),
                integer(raw, 'warDeclarationCount'), integer(raw, 'warDeclarationWithRoPActiveCount'),
                boolean(raw, 'wasSneakAttacked'), integer(raw, 'refuseContactUntilTurn', -1),
                DealKind.RIGHT_OF_PASSAGE in kinds, deals,
            )
    visibility = update_visibility(world, cities, units, scenario.rules, ownership, visibility)
    activity = text(object_field(root, 'barbarianInfo'), 'barbarianActivity', 'roaming')
    activities = {'none': -1, 'sedentary': 0, 'roaming': 1, 'restless': 2, 'raging': 3}
    completed_wonders = built_great_wonders(cities, scenario)
    saved_wonders = set(strings(root, 'greatWondersBuilt'))
    completed_wonders.update(index for index, building in enumerate(scenario.rules.buildings)
                             if building.name in saved_wonders)
    game_over = boolean(root, 'gameOver')
    winner = None
    if game_over and root.get('winner') is not None:
        winning_civilization = text(object_field(root, 'winner'), 'civilization')
        winner_owner = next((player.civilization for player in players if player.included and not player.barbarian
                      and scenario.civilizations[player.civilization].name == winning_civilization), None)
        if winner_owner is not None:
            # Legacy saves record the winning player without the victory kind or turn.
            winner = VictoryResult(winner_owner, None, None)
    game = GameState(scenario, world, players, units, cities, ownership, visibility,
                     completed_wonders, diplomacy, human, difficulty, scenario.seed,
                     year, turn, cleared_forests=set(saved.cleared_forests),
                     barbarian_activity=activities[activity], history=history, game_over=game_over,
                     winner=winner, player_order=tuple(owners.values()))
    recalculate_all_moods(game)
    game.validate()
    return game


def repair_legacy_building_icons(game: GameState, media: MediaCatalog) -> None:
    """Recover old zero rows only when installed BIQ building IDs match the save."""
    scenario = game.scenario
    rules = scenario.rules
    root = media.settings.civ3_root
    if root is None or media.settings.standalone or sum(building.icon_row == 0 for building in rules.buildings) < 2:
        return
    default_biq = case_insensitive_file(root, 'Conquests/conquests.biq')
    if default_biq is None:
        return
    encoding = scenario.scenario.encoding
    try:
        original = Scenario.load(default_biq, encoding)
        original_rows = [(index, Record(row, 'BLDG', encoding).text(100, 32))
                         for index, row in enumerate(original.sections.get('BLDG', ()))]
        original_rows = [(index, key) for index, key in original_rows if key != 'BLDG_Wealth']
        if [key for _, key in original_rows] != [building.civilopedia_entry for building in rules.buildings]:
            return
        catalog = MediaCatalog(media.project, media.settings)
        catalog.mod_paths = list(scenario.options.mod_paths)
        pedia = PediaIcons.load_layers(catalog.resolve_all('Text/PediaIcons.txt', required=False), encoding)
    except (OSError, ValueError):
        return
    scenario.rules = replace(rules, buildings=tuple(
        replace(building, icon_row=pedia.building_row(key, row)) if building.icon_row == 0 else building
        for building, (row, key) in zip(rules.buildings, original_rows, strict=True)))


def load_legacy_json(path: Path, *, encoding: str = 'cp1252') -> GameState:
    if path.stat().st_size > MAX_SAVE_BYTES:
        raise ValueError('Legacy JSON save exceeds the supported size')
    if path.suffix.lower() != '.zip' or not is_zipfile(path):
        return decode_legacy_game(read_object(path), path, encoding=encoding)
    with ZipFile(path) as archive:
        entries = [entry for entry in archive.infolist()
                   if not entry.is_dir() and Path(entry.filename).suffix.lower() == '.json']
        if len(entries) != 1:
            raise ValueError('Legacy ZIP save must contain exactly one JSON file')
        entry = entries[0]
        if entry.file_size > MAX_SAVE_BYTES:
            raise ValueError('Archived legacy save exceeds the supported size')
        with archive.open(entry) as stream:
            raw = stream.read(MAX_SAVE_BYTES + 1)
        if len(raw) > MAX_SAVE_BYTES:
            raise ValueError('Archived legacy save exceeds the supported size')
    root = cast(Json, json.loads(raw.decode('utf-8-sig')))
    if not isinstance(root, dict):
        raise ValueError('Expected a legacy save JSON object')
    return decode_legacy_game(root, path, encoding=encoding)
