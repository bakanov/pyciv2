"""Convert decoded Conquests save records into typed game state."""
from dataclasses import replace
from pathlib import Path
from struct import iter_unpack, unpack_from

from .binary import Record
from .borders import calculate_ownership
from .building_rules import BuildingEffect
from .building_effects import culture_rates
from .cities import CitizenMood, City, CityBuilding, Resident, built_great_wonders, restore_biq_wealth
from .diplomacy import Relationship, initialize_diplomacy
from .game_state import GameState
from .inflows import Inflow
from .legacy_sav import LegacySave, read_runtime
from .players import Player
from .scenario import Scenario
from .scenario_model import ScenarioDefinition
from .visibility import TileKnowledge, update_visibility
from .world import WorldMap
from .world_size import WorldSize

# Index zero means the citizen does not work a tile.
_WORKED_OFFSETS = ((0, 0), (1, -1), (2, 0), (1, 1), (0, 2), (-1, 1),
                   (-2, 0), (-1, -1), (0, -2), (1, -3), (2, -2), (3, -1),
                   (3, 1), (2, 2), (1, 3), (-1, 3), (-2, 2), (-3, 1),
                   (-3, -1), (-2, -2), (-1, -3))


def load_legacy_game(path: Path, default_biq: Path, *, encoding: str = 'cp1252') -> GameState:
    save = LegacySave.load(path)
    defaults = Scenario.load(default_biq, encoding)
    embedded = Scenario.from_bytes(bytes(save.embedded_rules), encoding, embedded=True) if save.embedded_rules else defaults
    definition = ScenarioDefinition.from_scenarios(path, embedded, defaults, include_map=False)
    return assemble_legacy_game(save, definition)


def assemble_legacy_game(save: LegacySave, definition: ScenarioDefinition) -> GameState:
    """Assemble a save using the matching merged scenario definition."""
    rules = definition.rules
    decoded = read_runtime(save, rules, encoding=definition.scenario.encoding)
    map_data = decoded.map
    world = WorldMap(map_data.width, map_data.height, bool(map_data.flags & 1),
                     bool(map_data.flags & 2), bool(map_data.flags & 4), map_data.seed,
                     map_data.civilization_count, map_data.civilization_distance,
                     (), map_data.tiles, (), (), ())
    active = [leader for leader in decoded.leaders if leader.civilization >= 0]
    slot_to_civ = {leader.slot: leader.civilization for leader in active}
    if (len(slot_to_civ) != len(active) or len(set(slot_to_civ.values())) != len(active)
            or any(not 0 <= slot < 32 or not 0 <= civ < len(definition.civilizations)
                   for slot, civ in slot_to_civ.items())):
        raise ValueError('Invalid or duplicate SAV player or civilization index')
    human_slots = [slot for slot in slot_to_civ if save.game.human_players & (1 << slot)]
    if len(human_slots) != 1:
        raise ValueError('SAV import requires exactly one human player')
    human = slot_to_civ[human_slots[0]]
    difficulty = save.game.difficulty
    if not 0 <= difficulty < len(definition.difficulties):
        raise ValueError('Invalid SAV difficulty')

    continents, = unpack_from('<i', save.runtime, 300)
    technology_offset = 856 + 4 * continents
    masks = tuple(mask for mask, in iter_unpack(
        '<I', save.runtime[technology_offset:technology_offset + 4 * len(rules.technologies)]))
    players = [Player(civ.index, False, civ.index == human, civ.index == human,
                      0, 0, 0, civ.primary_color, civ.secondary_color)
               for civ in definition.civilizations]
    visibility = {player.civilization: TileKnowledge() for player in players}
    for leader in active:
        player = players[leader.civilization]
        player.included = True
        player.defeated = not player.barbarian and not bool(save.game.remaining_players & (1 << leader.slot))
        player.government, player.era, player.gold = leader.government, leader.era, leader.gold
        player.luxury_rate, player.science_rate, player.tax_rate = leader.spending
        player.anarchy_until = save.game.turn + leader.anarchy_turns if leader.anarchy_turns > 0 else 0
        player.beakers, player.turns_researched = leader.beakers, leader.turns_researched
        player.researching = leader.researching if leader.researching >= 0 else None
        player.research_queue = list(leader.research_queue)
        bit = 1 << leader.slot
        player.known_technologies = {index for index, mask in enumerate(masks) if mask & bit}
        visibility[player.civilization].reveal(world, {
            (tile.x, tile.y) for tile, mask in zip(world.tiles, map_data.explored_by, strict=True)
            if mask & bit
        })

    units = [replace(unit, owner=slot_to_civ[unit.owner]) for unit in decoded.units]
    cities: list[City] = []
    default = next(i for i, citizen in enumerate(rules.citizens) if citizen.default_citizen)
    specialist = next((i for i, citizen in enumerate(rules.citizens) if not citizen.default_citizen), default)
    global_rules = rules.global_rules[0]
    for source in decoded.cities:
        owner = slot_to_civ[source.owner]
        residents: list[Resident] = []
        for citizen in source.citizens:
            point = None
            if citizen.mood_or_role != 4 and citizen.worked_tile_index:
                if citizen.worked_tile_index >= len(_WORKED_OFFSETS):
                    raise ValueError("Invalid SAV worked-tile index")
                dx, dy = _WORKED_OFFSETS[citizen.worked_tile_index]
                tile = world.tile_at(source.x + dx, source.y + dy)
                if tile is not None:
                    point = (tile.x, tile.y)
            kind = default if point is not None else specialist
            if citizen.mood_or_role == 4:
                kind = citizen.specialist_type
            mood = CitizenMood(min(citizen.mood_or_role, CitizenMood.UNHAPPY))
            residents.append(Resident(kind, citizen.nationality, source.identifier, point, mood))
        buildings = [CityBuilding(entry.index, slot_to_civ[entry.builder], entry.year, entry.culture)
                     for entry in source.buildings if entry.usable]
        culture = {civ: source.culture_by_slot[slot] for slot, civ in slot_to_civ.items()
                   if source.culture_by_slot[slot] or civ == owner}
        level = int(len(residents) > global_rules.maximum_level1_city_size) + int(
            len(residents) > global_rules.maximum_level2_city_size)
        city = City(source.identifier, owner, source.name, source.x, source.y,
                    any(rules.buildings[b.building].effects & BuildingEffect.CENTER_OF_EMPIRE
                        for b in buildings), False, level, 0, False, None,
                    residents=residents, buildings=buildings, culture=culture,
                    food_stored=source.food, shields_stored=source.shields)
        if source.production_type == 0:
            city.select_inflow(Inflow.WEALTH)
        elif source.production_type == 1:
            city.select_building(source.production_index)
        elif source.production_type == 2:
            city.select_unit(source.production_index)
        else:
            raise ValueError(f'Unknown SAV production type: {source.production_type}')
        cities.append(city)
    restore_biq_wealth(cities, rules)
    sizes = definition.scenario.sections.get('WSIZ', definition.defaults.sections.get('WSIZ', []))
    size = definition.world_size
    if 0 <= map_data.world_size_id < len(sizes):
        size = WorldSize.from_record(Record(sizes[map_data.world_size_id], 'WSIZ', definition.scenario.encoding))
    options = replace(definition.options, victory_flags=save.game.victory_flags)
    scenario = replace(definition, world=world, seed=map_data.seed, world_size=size, options=options,
                       selected_civilization=definition.civilizations[human].name,
                       selected_difficulty=definition.difficulties[difficulty].name)
    rates = culture_rates(cities, players, world, rules, save.game.year)
    ownership = calculate_ownership(world, cities, 13, rates)
    visibility = update_visibility(world, cities, units, rules, ownership, visibility)
    diplomacy = initialize_diplomacy(scenario.options, players)
    for leader in active:
        owner = leader.civilization
        for slot, rival in slot_to_civ.items():
            if owner == rival:
                continue
            relation = leader.relations[slot]
            if relation.contact or relation.war or relation.passage or relation.protection:
                players[owner].contacts.add(rival)
                diplomacy.relationships[owner, rival] = Relationship(
                    at_war=relation.war, mutual_protection=relation.protection,
                    war_declaration_count=relation.declarations, was_sneak_attacked=relation.sneak_attack,
                    refuse_contact_until_turn=save.game.turn + relation.refused_turns
                    if relation.refused_turns > 0 else -1,
                    right_of_passage=relation.passage,
                )
    game = GameState(scenario, world, players, units, cities, ownership, visibility,
                     built_great_wonders(cities, scenario),
                     diplomacy,
                     human, difficulty, map_data.seed, save.game.year, save.game.turn)
    game.validate()
    return game
