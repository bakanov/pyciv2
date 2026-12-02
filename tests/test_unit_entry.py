from dataclasses import replace
from pathlib import Path
import unittest

from openciv3.city_production import create_city_unit
from openciv3.diplomacy import Relationship
from openciv3.json_rules import decode_rule_catalog, records
from openciv3.standalone import load_ruleset
from openciv3.unit_entry import EntryIndex, EntryIntent as I, can_carry, resolve_entry, transports_to_board, free_capacity
from openciv3.unit_rules import UnitAbility, UnitDomain, UnitOrder
from openciv3.world import Overlay
import test_city_production


class UnitEntryTests(unittest.TestCase):
    def fixture(self):
        game, city = test_city_production.CityProductionTests().fixture()
        kind = replace(game.scenario.rules.units[0], attack=1, defense=1,
                       abilities=0, orders=UnitOrder.LOAD, capacity=0)
        game.scenario.rules = replace(game.scenario.rules, units=(kind,))
        unit = create_city_unit(game, city, 0)
        game.players[unit.owner].human = True
        tile = game.world.tile_at(12, 10)
        game.visibility[unit.owner].known.add((12, 10))
        game.visibility[unit.owner].visible.add((12, 10))
        return game, unit, tile

    def test_diplomacy_and_civilian_intents(self):
        game, unit, tile = self.fixture()
        other = replace(unit, id=1, owner=1, x=12)
        game.units.append(other)
        self.assertEqual(resolve_entry(game, unit, tile), I.WAR_DECLARATION)
        game.diplomacy.membership = {unit.owner: 1, other.owner: 1}
        self.assertEqual(resolve_entry(game, unit, tile), I.NOTICE_ALLIANCE)
        game.diplomacy.relationships[unit.owner, other.owner] = Relationship(at_war=True)
        self.assertEqual(resolve_entry(game, unit, tile), I.FIGHT)
        game.scenario.rules = replace(game.scenario.rules,
            units=(replace(game.scenario.rules.units[0], attack=0, defense=0),))
        self.assertEqual(resolve_entry(game, unit, tile), I.NOTICE_UNIT)
        game.units.remove(other)
        self.assertEqual(resolve_entry(game, unit, replace(tile, overlays=Overlay.BARBARIAN_CAMP)), I.NOTICE_CITY)

    def test_hidden_units_and_foreign_cities(self):
        game, unit, tile = self.fixture()
        game.units.append(replace(unit, id=1, owner=1, x=12))
        game.visibility[unit.owner].visible.clear()
        self.assertEqual(resolve_entry(game, unit, tile), I.MOVE_FREELY)
        game.cities.append(replace(game.cities[0], id=1, owner=1, x=12))
        self.assertEqual(resolve_entry(game, unit, tile), I.DISABLED)
        game.visibility[unit.owner].known.clear()
        self.assertEqual(resolve_entry(game, unit, tile), I.MOVE_FREELY)

    def test_impassable_wheels_roads_and_camp_exception(self):
        game, unit, tile = self.fixture()
        terrains = list(game.scenario.rules.terrains)
        terrains[tile.overlay_terrain] = replace(terrains[tile.overlay_terrain], impassable=False, impassable_by_wheeled=True)
        game.scenario.rules = replace(game.scenario.rules, terrains=tuple(terrains),
            units=(replace(game.scenario.rules.units[0], abilities=UnitAbility.WHEELED),))
        self.assertEqual(resolve_entry(game, unit, replace(tile, overlays=Overlay(0))), I.DISABLED)
        self.assertEqual(resolve_entry(game, unit, replace(tile, overlays=Overlay.ROAD)), I.MOVE_FREELY)
        self.assertEqual(resolve_entry(game, unit, replace(tile, overlays=Overlay.RAILROAD)), I.MOVE_FREELY)
        self.assertEqual(resolve_entry(game, unit, replace(tile, overlays=Overlay.BARBARIAN_CAMP)), I.MOVE_FREELY)
        self.assertEqual(resolve_entry(game, unit, None), I.DISABLED)
        knowledge = game.visibility[unit.owner]
        point = tile.x, tile.y
        knowledge.visible.discard(point)
        knowledge.known_overlays[point] = Overlay.RAILROAD
        untracked = replace(tile, overlays=Overlay(0))
        self.assertEqual(resolve_entry(game, unit, untracked), I.MOVE_FREELY)
        self.assertEqual(resolve_entry(game, unit, untracked, respect_fog=False), I.DISABLED)
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, units=(replace(rules.units[0], abilities=UnitAbility.IMMOBILE),))
        self.assertEqual(resolve_entry(game, unit, replace(tile, overlays=Overlay.RAILROAD)), I.DISABLED)

    def test_json_terrain_passability_uses_configured_ability_and_improvement(self):
        game, unit, tile = self.fixture()
        root = load_ruleset(Path(__file__).resolve().parents[1] / 'C7')
        row = next(row for row in records(root, 'terrainTypes') if row['key'] == 'grassland')
        row['impassableTo'] = {'radar': ['fortress']}
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, terrains=decode_rule_catalog(root).terrains,
                                      units=(replace(rules.units[0], abilities=UnitAbility.RADAR),))
        grassland = replace(tile, overlay_terrain=2)
        self.assertEqual(resolve_entry(game, unit, replace(grassland, overlays=Overlay.ROAD), respect_fog=False), I.DISABLED)
        fortified = replace(grassland, overlays=Overlay.FORTRESS)
        self.assertEqual(resolve_entry(game, unit, fortified, respect_fog=False), I.MOVE_FREELY)
        row['impassable'] = True
        game.scenario.rules = replace(game.scenario.rules, terrains=decode_rule_catalog(root).terrains)
        self.assertEqual(resolve_entry(game, unit, fortified, respect_fog=False), I.DISABLED)

    def test_transport_capacity_and_preference(self):
        game, unit, tile = self.fixture()
        transport = replace(game.scenario.rules.units[0], domain=UnitDomain.SEA, orders=UnitOrder.UNLOAD, capacity=3)
        game.scenario.rules = replace(game.scenario.rules,
                                      units=(*game.scenario.rules.units, transport, replace(transport, capacity=5)))
        empty = replace(unit, id=1, prototype=1, x=12)
        occupied = replace(empty, id=2)
        cargo = replace(unit, id=3, x=12, transported_by=2)
        crowded = replace(empty, id=5, prototype=2)
        game.units.extend((empty, occupied, cargo, crowded))
        game.units.extend(replace(cargo, id=index, transported_by=crowded.id) for index in range(6, 10))
        water = replace(tile, base_terrain=11)
        self.assertEqual([u.id for u in transports_to_board(game, unit, water)], [1, 2, 5])
        self.assertEqual(resolve_entry(game, unit, water), I.LOAD)
        self.assertEqual(resolve_entry(game, unit, water, index=EntryIndex.from_game(game)), I.LOAD)
        self.assertEqual(free_capacity(game, occupied), 2)
        game.units.extend((replace(cargo, id=4), replace(cargo, id=10)))
        self.assertEqual([u.id for u in transports_to_board(game, unit, water)], [1, 5])
        crowded.hit_points = 0
        empty.hit_points = 0
        self.assertEqual(transports_to_board(game, unit, water), [])
        empty.hit_points = 1
        empty.owner = 1
        self.assertEqual(resolve_entry(game, unit, water), I.DISABLED)
        self.assertEqual(resolve_entry(game, unit, water, index=EntryIndex.from_game(game)), I.DISABLED)

    def test_transport_specializations_filter_ground_passengers(self):
        game, unit, tile = self.fixture()
        rules = game.scenario.rules
        passenger = rules.units[0]
        ship = replace(passenger, domain=UnitDomain.SEA, orders=UnitOrder.UNLOAD, capacity=2)
        transport = replace(unit, id=1, prototype=1, x=12)
        game.units.append(transport)
        water = replace(tile, base_terrain=11)
        cases = (
            (UnitAbility.CAN_CARRY_AIRCRAFT, UnitAbility.FOOT_SOLDIER, False),
            (UnitAbility.CAN_CARRY_FOOT_UNITS_ONLY, UnitAbility.WHEELED, False),
            (UnitAbility.CAN_CARRY_FOOT_UNITS_ONLY, UnitAbility.FOOT_SOLDIER, True),
            (UnitAbility.CAN_CARRY_TACTICAL_MISSILES, UnitAbility.FOOT_SOLDIER, False),
            (UnitAbility.CAN_CARRY_TACTICAL_MISSILES, UnitAbility.TACTICAL_MISSILE, True),
        )
        for restriction, ability, allowed in cases:
            with self.subTest(restriction=restriction, ability=ability):
                game.scenario.rules = replace(
                    rules, units=(replace(passenger, abilities=ability), replace(ship, abilities=restriction)))
                self.assertEqual(transports_to_board(game, unit, water), [transport] if allowed else [])

    def test_packaged_transport_passenger_types(self):
        rules = decode_rule_catalog(load_ruleset(Path(__file__).resolve().parents[1] / 'C7'))
        units = {unit.name: unit for unit in rules.units}
        self.assertTrue(can_carry(units['Helicopter'], units['Infantry']))
        self.assertFalse(can_carry(units['Helicopter'], units['Tank']))
        self.assertTrue(can_carry(units['Nuclear Submarine'], units['Tactical Nuke']))
        self.assertFalse(can_carry(units['Nuclear Submarine'], units['Infantry']))

    def test_air_sea_and_distant_foreign_tiles(self):
        game, unit, tile = self.fixture()
        kind = game.scenario.rules.units[0]
        for domain in (UnitDomain.SEA, UnitDomain.AIR):
            game.scenario.rules = replace(game.scenario.rules, units=(replace(kind, domain=domain),))
            self.assertEqual(resolve_entry(game, unit, tile), I.DISABLED)
        game.scenario.rules = replace(game.scenario.rules, units=(replace(kind, domain=UnitDomain.SEA),))
        self.assertEqual(resolve_entry(game, unit, game.world.tile_at(10, 10)), I.MOVE_FREELY)
        game.scenario.rules = replace(game.scenario.rules, units=(kind,))
        far = game.world.tile_at(14, 10)
        game.visibility[unit.owner].known.add((14, 10))
        game.visibility[unit.owner].visible.add((14, 10))
        game.units.append(replace(unit, id=1, owner=1, x=14))
        self.assertEqual(resolve_entry(game, unit, far), I.DISABLED)
        self.assertTrue(I.LOAD.peaceful)
        self.assertTrue(I.FIGHT.enterable)
        self.assertFalse(I.WAR_DECLARATION.enterable)
        self.assertTrue(I.WAR_DECLARATION.forceable)
