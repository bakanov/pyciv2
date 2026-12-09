"""Build the portable Merchant Coast opening using the standard Python rules."""
from dataclasses import replace
from pathlib import Path
from random import Random

from openciv3.city_economy import city_food
from openciv3.harbor_trade import enable_harbor_trade
from openciv3.json_io import read_object
from openciv3.json_rules import decode_standalone_scenario
from openciv3.game_state import GameState
from openciv3.research import select_research
from openciv3.savegame import save
from openciv3.standalone import standalone_ruleset
from openciv3.turn_controller import HumanTurn, TurnController
from openciv3.world import Overlay, OwnerKind, PlacedCity, PlacedUnit, Tile, WorldMap
from openciv3.world_textures import assign_textures

WIDTH, HEIGHT, SEED = 44, 32, 731
# Both Roman ports face the same strait. Only Ostia has a market at the start.
TOWNS = (
    ('Ostia', 'Rome', 18, 12, 4, ('Palace', 'Marketplace', 'Harbor', 'Granary')),
    ('Puteoli', 'Rome', 34, 12, 3, ('Harbor',)),
    ('Luoyang', 'China', 8, 6, 7, ('Palace', 'Marketplace', 'Aqueduct')),
    ('Carthage', 'Carthage', 8, 20, 6, ('Palace', 'Marketplace', 'Harbor', 'Aqueduct')),
    ('Busan', 'Korea', 32, 20, 5, ('Palace', 'Marketplace', 'Harbor')),
)


def opening() -> TurnController:
    rules_path = Path(__file__).resolve().parents[1] / 'GameModes/civ3/ruleset.json'
    definition, sizes = decode_standalone_scenario(standalone_ruleset(read_object(rules_path)),
                                                  Path('GameModes/civ3/ruleset.json'))
    rules = definition.rules
    civs = {c.name: c.index for c in definition.civilizations}
    buildings = {item.name: i for i, item in enumerate(rules.buildings)}
    units = {item.name: i for i, item in enumerate(rules.units)}
    # Standalone art omits Rome's Legionary. Its ordinary Swordsman fills that
    # slot on this board so the iron lease unlocks a selectable production item.
    sword = units['Swordsman']
    rules = replace(rules, units=tuple(replace(u, available_to=tuple(sorted({*u.available_to, civs['Rome']})))
                                       if i == sword else u for i, u in enumerate(rules.units)))
    definition.rules = rules
    goods = {item.name: i for i, item in enumerate(rules.resources)}
    eligible = tuple(dict.fromkeys(civs[civ] for _, civ, *_ in TOWNS))
    cities, guards = [], []
    for name, nation, x, y, size, sites in TOWNS:
        owner = civs[nation]
        cities.append(PlacedCity(False, 'Palace' in sites, name, OwnerKind.CIVILIZATION,
                                 tuple(buildings[s] for s in sites), 25, owner, size, x, y, 1, 2, False))
        guards.append(PlacedUnit(OwnerKind.CIVILIZATION, 1, owner, units['Spearman'], -1, x, y, '', False))
    guards.append(PlacedUnit(OwnerKind.CIVILIZATION, 1, civs['Rome'], units['Worker'], -1, 34, 12, '', False))
    resources = {(8, 6): 'Iron', (10, 6): 'Iron', (18, 12): 'Wines', (16, 12): 'Wines',
                 (8, 20): 'Horses', (10, 20): 'Horses', (7, 5): 'Wheat', (9, 7): 'Wheat',
                 (10, 8): 'Cattle', (9, 21): 'Fish', (35, 11): 'Fish'}
    # Each pair leaves one domestic copy after a resource export. The extra
    # goods let a player compare a broad catalog before researching later eras.
    for good, deposits in {
        'Furs': ((34, 10), (36, 12)), 'Silks': ((6, 6), (8, 8)),
        'Dyes': ((7, 7), (9, 5)), 'Spices': ((8, 22), (7, 21)),
        'Gems': ((32, 22), (31, 21)), 'Incense': ((34, 20), (33, 21)),
    }.items():
        resources.update(dict.fromkeys(deposits, good))
    tiles = []
    for y in range(HEIGHT):
        for x in range(y % 2, WIDTH, 2):
            north_edge = 12 if 4 <= x <= 38 else 10
            south_edge = 20 if 4 <= x <= 38 else 22
            water = north_edge < y < south_edge or x < 2 or x >= WIDTH - 2
            terrain = 11 if water else 1 if (x + 3 * y) % 9 < 3 else 2
            overlay = terrain
            if not water and y not in range(5, 23) and (x + y) % 5 == 0:
                overlay = 7
            road = (any(abs(x - tx) + abs(y - ty) <= 5 for _, _, tx, ty, *_ in TOWNS)
                    or (y == 8 and 8 <= x <= 18) or (x == 18 and 8 <= y <= 12))
            farm = x <= 12 and y <= 9
            goods_name = resources.get((x, y))
            if goods_name == 'Fish' and not water:
                goods_name = None
            improvements = (Overlay.ROAD if road and not water else Overlay(0))
            if farm and not water:
                improvements |= Overlay.IRRIGATION
            tiles.append(Tile(x, y, goods[goods_name] if goods_name is not None else -1, 0, 0, terrain, overlay,
                              0 if y <= north_edge else 1 if not water else 2, 0, improvements,
                              1 if terrain == 2 else 0, 0, -1, -1, -1, False, 0, 0))
    world = assign_textures(WorldMap(WIDTH, HEIGHT, False, False, False, SEED, len(eligible), 6,
                                     (), tuple(tiles), tuple(cities), tuple(guards), ()))
    definition = replace(definition, world=world, world_size=sizes[0], seed=SEED,
                         selected_civilization='Rome', selected_difficulty='Chieftain',
                         assigned_civilizations=eligible, options=replace(definition.options,
                              allowed_civilizations=eligible, map_visible=True, start_year=-500, victory_flags=8))
    game = GameState.from_scenario(definition)
    techs = {i for i, t in enumerate(rules.technologies) if t.name in (
        'Bronze Working', 'Iron Working', 'Alphabet', 'Pottery', 'Masonry', 'The Wheel', 'Writing',
        'Mathematics', 'Currency', 'Map Making', 'Horseback Riding', 'The Republic', 'Code of Laws',
        'Philosophy', 'Ceremonial Burial', 'Warrior Code', 'Construction')}
    government = next(i for i, gov in enumerate(rules.governments) if 'republic' in gov.name.lower())
    for nation, starting_gold in (('Rome', 70), ('China', 96), ('Carthage', 120), ('Korea', 18)):
        owner = civs[nation]
        player = game.players[owner]
        player.known_technologies.update(techs)
        player.contacts.update(set(eligible) - {owner})
        player.gold, player.government = starting_gold, government
        player.tax_rate, player.science_rate, player.luxury_rate = 7, 2, 1
    select_research(game, game.players[civs['Rome']], next(i for i, t in enumerate(rules.technologies)
                                                         if t.name == 'Literature'))
    # The merchant knows both parties and can introduce a supplier to a buyer.
    game.players[civs['China']].contacts.discard(civs['Carthage'])
    game.players[civs['Carthage']].contacts.discard(civs['China'])
    for city in game.cities:
        city.select_unit(units['Spearman'])
    capital, second = game.cities[:2]
    capital.select_unit(units['Swordsman'])
    capital.shields_stored = 12
    second.select_building(buildings['Marketplace'])
    rival = next(c for c in game.cities if c.name == 'Carthage')
    rival.select_unit(units['Swordsman'])
    rival.shields_stored = 20
    for city in game.cities:
        food = city_food(game, city)
        city.food_stored = max(0, food.food_box - food.surplus - 3) if city is capital else 4
    enable_harbor_trade(game)
    controller = TurnController(game, Random(SEED))
    assert isinstance(controller.advance(), HumanTurn)
    controller.game.validate()
    return controller


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    save(opening(), parser.parse_args().destination)
