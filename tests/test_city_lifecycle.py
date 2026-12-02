from dataclasses import replace
from random import Random
import struct
import unittest

from openciv3.city_lifecycle import destroy_city, capital_score, relocate_capital, ransack_city
from openciv3.citizen_allocation import allocate_citizens
from openciv3.city_culture import refresh_ownership
from openciv3.city_production import advance_building_production, create_city_unit
from openciv3.cities import CityBuilding
from openciv3.victory import can_launch_spaceship
from openciv3.binary import Record
from openciv3.scenario_model import CITY_ELIMINATION, ScenarioOptions
from openciv3.savegame import dumps, loads
from openciv3.turn_controller import TurnController
from openciv3.unit_rules import UnitOrder
from openciv3.building_rules import BuildingEffect as E
import test_city_production
import test_production_eligibility
import test_scenarios


class CityLifecycleTests(unittest.TestCase):
    def fixture(self):
        game,city = test_city_production.CityProductionTests().fixture()
        game.scenario.rules = replace(game.scenario.rules,
            units=(replace(game.scenario.rules.units[0],orders=UnitOrder.LOAD),))
        return game,city

    def second(self,game,city):
        second = replace(city,id=1,name='Second',x=14,capital=False,buildings=[],
            culture=dict(city.culture),residents=[replace(r,city=1,tile_worked=None) for r in city.residents])
        game.cities.append(second)
        refresh_ownership(game)
        allocate_citizens(game.scenario,game.cities,game.players,game.ownership)
        return second

    def test_destruction_preserves_surviving_ids_and_reassigns_borders(self):
        game,city = self.fixture()
        second = self.second(game,city)
        kind = replace(game.scenario.rules.units[0], capacity=1, orders=UnitOrder.LOAD | UnitOrder.UNLOAD)
        game.scenario.rules = replace(game.scenario.rules, units=(kind,))
        unit = create_city_unit(game,city,0)
        passenger = create_city_unit(game,city,0)
        passenger.transported_by = unit.id
        visitor = create_city_unit(game,city,0)
        visitor.owner = 1
        refresh_ownership(game)
        result = destroy_city(game,city)
        self.assertEqual(result.city_id,0)
        self.assertEqual(result.removed_units, (unit.id, passenger.id))
        self.assertIn(visitor,game.units)
        self.assertEqual([c.id for c in game.cities],[1])
        self.assertEqual(result.new_capital,1)
        self.assertEqual(city.size,0)
        self.assertNotIn(0,game.ownership.values())
        self.assertEqual(game.allocate_city_id(),2)
        self.assertTrue(next(city for city in game.cities if city.id == second.id).capital)
        game.validate()
        with self.assertRaises(ValueError):
            destroy_city(game,city)

    def test_completing_a_palace_moves_capital_and_spaceship_parts(self):
        game, capital = self.fixture()
        self.second(game, capital)
        capital, destination = game.cities
        capital.capital = True
        _, _, template = test_production_eligibility.BuildingEligibilityTests().fixture()
        palace = replace(template, effects=E.CENTER_OF_EMPIRE, cost=10)
        part = replace(template, spaceship_part=0)
        game.scenario.rules = replace(game.scenario.rules, buildings=(palace, part))
        existing_part = CityBuilding(1, capital.owner)
        capital.buildings = [CityBuilding(0, capital.owner), existing_part]
        destination.shields_stored = 1000
        destination.select_building(0)

        completed = advance_building_production(game, destination, 0)

        self.assertIsNotNone(completed)
        self.assertFalse(capital.capital)
        self.assertTrue(destination.capital)
        self.assertEqual(capital.buildings, [])
        self.assertCountEqual(destination.buildings, [completed, existing_part])
        game.validate()

    def test_completed_parts_move_to_the_capital_and_conquest_clears_legacy_progress(self):
        game, city = self.fixture()
        self.second(game, city)
        city, producer = game.cities
        city.capital = True
        _, _, template = test_production_eligibility.BuildingEligibilityTests().fixture()
        enabler = replace(template, effects=E.BUILD_SPACESHIP_PARTS)
        component = replace(template, spaceship_part=0)
        rules = game.scenario.rules
        game.scenario.rules = replace(rules, buildings=(enabler, component),
                                      global_rules=(replace(rules.global_rules[0], spaceship_parts=(2,)),))
        game.scenario.options = replace(game.scenario.options, victory_flags=2)
        city.buildings = [CityBuilding(0, city.owner)]
        producer.shields_stored = 1000
        producer.select_building(1)
        self.assertIsNotNone(advance_building_production(game, producer, 0))
        self.assertEqual([item.building for item in city.buildings], [0, 1])
        self.assertFalse(producer.buildings)

        # Legacy saves can still store a part in the city that built it.
        producer.buildings = [CityBuilding(0, city.owner), CityBuilding(1, city.owner)]
        self.assertTrue(can_launch_spaceship(game, city.owner))
        destroy_city(game, city, conquered=True)
        self.assertTrue(producer.capital)
        self.assertEqual([item.building for item in producer.buildings], [0])
        self.assertFalse(can_launch_spaceship(game, city.owner))

    def test_city_elimination_counts_conquests_and_keeps_progress_on_reload(self):
        game, capital = self.fixture()
        city = self.second(game, capital)
        extra = replace(city, id=2, x=16, residents=[
            replace(resident, city=2, tile_worked=None) for resident in city.residents])
        game.cities.append(extra)
        refresh_ownership(game)
        allocate_citizens(game.scenario, game.cities, game.players, game.ownership)
        ids = (capital.owner, 1)
        raw = bytearray(test_scenarios.game(ids))
        struct.pack_into('<H', raw, 16 + len(ids) * 4, CITY_ELIMINATION)
        struct.pack_into('<i', raw, 5324 + len(ids) * 8, 2)
        game.scenario.scenario.sections['GAME'] = [memoryview(raw)]
        options = ScenarioOptions.from_record(Record(memoryview(raw), 'GAME'), len(game.players))
        self.assertTrue(options.victory_flags & CITY_ELIMINATION)
        game.scenario.options = replace(game.scenario.options, victory_flags=options.victory_flags)
        self.assertEqual(game.scenario.city_elimination_limit, 2)

        self.assertFalse(destroy_city(game, city, conquered=True).defeated)
        self.assertEqual(game.players[capital.owner].cities_lost, 1)
        game.turn = 1
        game.players[game.human_player].has_played_current_turn = False
        controller = TurnController(game, Random(0))
        controller.advance()
        reloaded = loads(dumps(controller)).game
        self.assertEqual(reloaded.players[capital.owner].cities_lost, 1)
        target = next(city for city in reloaded.cities if city.id == extra.id)
        rules = reloaded.scenario.rules
        settler_type = replace(rules.units[0], orders=UnitOrder.BUILD_CITY)
        reloaded.scenario.rules = replace(rules, units=(settler_type,))
        settler = create_city_unit(reloaded, target, 0)
        settler.x, settler.y = 2, 2
        result = destroy_city(reloaded, target, conquered=True)
        self.assertIn(settler.id, result.removed_units)
        self.assertIn(capital.owner, result.defeated)
        self.assertFalse(any(city.owner == capital.owner for city in reloaded.cities))
        reloaded.validate()

    def test_last_city_eliminates_owner_and_remaining_army(self):
        game,city = self.fixture()
        unit = create_city_unit(game,city,0)
        unit.x,unit.y = 2,2
        result = destroy_city(game,city)
        self.assertEqual(result.defeated,(city.owner,))
        self.assertEqual(result.removed_units,(unit.id,))
        self.assertTrue(game.players[city.owner].defeated)
        self.assertEqual(game.units,[])
        self.assertEqual(game.ownership,{})
        game.validate()

    def test_last_city_with_no_units_still_eliminates(self):
        game,city = self.fixture()
        self.assertEqual(destroy_city(game,city).defeated,(city.owner,))
        game.validate()

    def test_settler_outside_lost_city_preserves_civilization(self):
        game,city = self.fixture()
        game.scenario.rules = replace(game.scenario.rules,
            units=(replace(game.scenario.rules.units[0],orders=UnitOrder.BUILD_CITY),))
        settler = create_city_unit(game,city,0)
        settler.x,settler.y = 2,2
        result = destroy_city(game,city)
        self.assertEqual(result.defeated,())
        self.assertFalse(game.players[city.owner].defeated)
        self.assertIn(settler,game.units)
        game.validate()

    def test_capital_score_nationality_garrison_and_palace(self):
        game,city = self.fixture()
        self.second(game,city)
        city, second = game.cities
        city.capital = False
        second.residents[0].nationality = 1
        self.assertGreater(capital_score(game,city),capital_score(game,second))
        _,_,palace = test_production_eligibility.BuildingEligibilityTests().fixture()
        game.scenario.rules = replace(game.scenario.rules,buildings=(replace(palace,effects=E.CENTER_OF_EMPIRE),))
        city.buildings.clear()
        for _ in range(3):
            create_city_unit(game,second,0)
        self.assertIs(relocate_capital(game,city.owner),second)
        self.assertEqual([b.building for b in second.buildings],[0])
        self.assertIsNone(relocate_capital(game,city.owner))
        self.assertEqual(len(second.buildings),1)

    def test_barbarian_raid_takes_quarter_without_destroying_city(self):
        game,city = self.fixture()
        barbarian = create_city_unit(game,city,0)
        barbarian.owner = 0
        game.players[city.owner].gold = 103
        result = ransack_city(game,barbarian,city)
        self.assertEqual(result.gold_taken,25)
        self.assertEqual(game.players[city.owner].gold,78)
        self.assertIn(city,game.cities)
        self.assertNotIn(barbarian,game.units)
        self.assertFalse(game.players[0].defeated)
        game.validate()
        barbarian = create_city_unit(game,city,0)
        barbarian.owner = 0
        game.players[city.owner].gold = -4
        self.assertEqual(ransack_city(game,barbarian,city).gold_taken,0)
        self.assertEqual(game.players[city.owner].gold,-4)
